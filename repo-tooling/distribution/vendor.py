#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Vendor tool for the Agent Assist companion middleware and design library.

The consumer refreshes itself: it fetches the commit its manifest pins,
depth 1, and runs *that checkout's* copy of this script against its own
root. No sibling checkout of this repo, and no copy of this tool, is kept
anywhere downstream.

    tmp=$(mktemp -d)
    git init -q "$tmp"
    git -C "$tmp" fetch -q --depth 1 <upstream url> <pinned commit>
    git -C "$tmp" checkout -q FETCH_HEAD
    python3 "$tmp/repo-tooling/distribution/vendor.py" sync  --consumer .
    python3 "$tmp/repo-tooling/distribution/vendor.py" check --consumer .
    rm -rf "$tmp"

"this repo" below always means the checkout this script lives in, which in
that flow is the fetched pin: `sync` vendors an archive of its HEAD and
records that commit, `check` diffs the consumer against it. Run from a full
checkout of this repo (the upstream itself) the commands are the same:

    uv run --no-project python repo-tooling/distribution/vendor.py init  --consumer <path>
    uv run --no-project python repo-tooling/distribution/vendor.py sync  --consumer <path>
    uv run --no-project python repo-tooling/distribution/vendor.py check --consumer <path>

Stdlib only (uses ``tomllib``, Python 3.11+). The ``tomllib`` import is
deferred into the functions that need it so ``--help`` works under any
Python 3 interpreter on PATH.

No network of its own (the consumer's fetch is the caller's step, above).
No pushing. This script never writes outside the consumer path it is told
about; it never touches this repo's own tree.

Ports the pattern of `cxas-session`'s `scripts/vendor.py`
(~/Projects/gecx-projects/cxas-session/scripts/vendor.py), not its code: this
repo has no per-module trim registry (no `units.py`/`MODULES`), so units are
a small static table (`UNIT_SOURCES`) instead of an importable map. There is
also no dirty-upstream-checkout refusal like cxas-session's -- instead,
`sync` always vendors from a `git archive` of HEAD rather than the live
working tree, so a concurrent, unrelated in-flight edit elsewhere in this
repo (this tree routinely carries other workers' uncommitted work under
middleware/, frontend/, library/) can never be vendored by accident, and
what's copied always matches the commit the manifest records exactly --
which is also what makes `check`'s commit-archive diffing trustworthy. See
`.adlc/spec/companion-design-library.md` ("Consumer contract") for the
contract this implements.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

MANIFEST_NAME = "aa-companion.toml"

# Where `sync` lands a unit's sources by default. A consumer may override
# any destination by hand-editing the [paths] table the manifest records.
VENDOR_PREFIX = "vendor/aa-companion"

# The three units a consumer can select, and the repo-relative source paths
# each one carries. Per the spec's "Consumer contract":
#   middleware = middleware/gateway + middleware/client
#   library    = demo-build/reusable-assets/ (legacy manifest key stays stable)
#   hosts      = frontend/src/{cockpit,hosts,state,media,api,baseline,
#                design-system-gecx,styles}
UNIT_SOURCES: dict[str, tuple[str, ...]] = {
    "middleware": ("middleware/gateway", "middleware/client", "replay/service"),
    "library": ("library",),
    "hosts": (
        "frontend/src/cockpit",
        "frontend/src/hosts",
        "frontend/src/state",
        "frontend/src/media",
        "frontend/src/api",
        "frontend/src/baseline",
        "frontend/src/design-system-gecx",
        "frontend/src/styles",
    ),
}

DEFAULT_UNITS: tuple[str, ...] = tuple(UNIT_SOURCES)
# Opt-in units, never part of the default selection.
#   client = the Companion Kit alone, for a consumer that runs its own
#            backend and takes no gateway and no Replay service (the voice
#            pilot); `middleware` already carries this source, so the two
#            units are mutually exclusive.
# Replay units are source-owned projections, materialized from the same archive
# as every other unit. Their manifests never claim dirty working-tree content.
UNIT_SOURCES.update(
    {
        "client": ("middleware/client",),
        "replay": ("replay/client", "replay/models", "replay/service"),
        "replay-hosts": ("replay/hosts",),
    }
)
ALL_UNITS: tuple[str, ...] = tuple(UNIT_SOURCES)
REPLAY_SOURCES = {"replay/client", "replay/models", "replay/service", "replay/hosts"}
REPLAY_CLIENT_CORE = (
    "types.ts",
    "canonical-reducer.ts",
    "guidance-feed.ts",
    "recording.ts",
    "recording-schema.ts",
    "recording-schema-validator.ts",
)

# Sources that are a package directory with build/dev cruft alongside the
# parts that actually get vendored copy only the named artifacts, per the
# spec ("middleware/gateway (src, tests, pyproject, uv.lock)" etc.). Sources
# with no entry here (library, the frontend/src/* host templates) are
# copied whole, minus EXCLUDED_DIR_NAMES.
#
# `middleware/client` carries `testing/` (the portable UIM replay suite) and
# the two files a consumer needs to run the Kit's own checks on the right
# Node (`README.md`, `.node-version`). Its authoring-side neighbours --
# AGENTS.md, docs/, examples/, Makefile, template-ui/, package-lock.json --
# stay upstream: a consumer installs against its own lockfile.
ARTIFACT_ALLOWLIST: dict[str, tuple[str, ...]] = {
    "middleware/gateway": ("src", "tests", "pyproject.toml", "uv.lock"),
    "middleware/client": (
        "src",
        "tests",
        "testing",
        "package.json",
        "tsconfig.json",
        "README.md",
        ".node-version",
        "eslint.config.js",
        "package-lock.json",
        "tools",
        "companion-kit.source.json",
    ),
}

# Artifacts vendored only when the selected pin has them. Everything else in
# ARTIFACT_ALLOWLIST is required, and a pin missing it is an error rather
# than a quietly thinner copy. `testing/` arrives with the ported replay
# suite and `.node-version` is per-package, so an older pin has neither;
# when the pin has no copy, neither does the consumer -- `sync` deletes a
# stale one so the copy still matches its pin exactly.
OPTIONAL_ARTIFACTS: dict[str, frozenset[str]] = {
    "middleware/client": frozenset({"testing", ".node-version", "README.md", "eslint.config.js", "package-lock.json", "tools", "companion-kit.source.json"}),
}

# Kit tests that read files only this repository has (the example build's
# golden recording, the gateway's Python models) are integration checks for
# this console. They run here and never ship, so a consumer's copy of
# `tests/` passes on its own. `sync` leaves them out and `check` ignores them.
CONSOLE_ONLY_FILES: dict[str, frozenset[str]] = {
    "middleware/client": frozenset(
        {
            "tests/recording-schema.test.ts",
            "tests/recording.test.ts",
            "tests/replay.test.ts",
        }
    ),
}


def console_only_files(source_root: Path, source: str) -> frozenset[str]:
    # New GECX exports contain portable tests only. Older AA pins retain the
    # historical integration-test exclusions.
    if (source_root / "companion-kit.source.json").is_file():
        return frozenset()
    return CONSOLE_ONLY_FILES.get(source, frozenset())


def source_artifacts(source_root: Path, source: str, other: Path | None = None) -> tuple[str, ...] | None:
    artifacts = ARTIFACT_ALLOWLIST.get(source)
    if source == "middleware/client" and not any(
        (root / "companion-kit.source.json").is_file()
        for root in (source_root, other) if root is not None
    ):
        # Preserve the artifact contract of AA pins before the GECX handoff.
        assert artifacts is not None
        return tuple(name for name in artifacts if name not in {
            "package-lock.json", "eslint.config.js", "tools", "companion-kit.source.json",
        })
    return artifacts

# Never vendored, anywhere, and never counted as drift: a consumer's own
# installs and caches, the top-level `packages/` a consumer supplies for
# itself, and the run output of the portable replay suite (`results`,
# `test-results`, `.cache` under middleware/client/testing).
EXCLUDED_DIR_NAMES = (
    "node_modules",
    ".venv",
    "__pycache__",
    "packages",
    "results",
    "test-results",
    ".cache",
)


class VendorError(Exception):
    """A failure that names the thing that went wrong."""


def die(message: str) -> VendorError:
    return VendorError(message)


# --------------------------------------------------------------------------
# Paths
# --------------------------------------------------------------------------


def this_repo_root() -> Path:
    """The agent-assist-demo-console checkout this script lives in."""
    return Path(__file__).resolve().parents[2]


def default_dest(unit: str, source: str) -> str:
    """The destination `init` records for a source path, absent an override.

    `middleware/gateway` -> `vendor/aa-companion/middleware/gateway`;
    `library` -> `vendor/aa-companion/library`; a `hosts` source keeps only
    its basename under `vendor/aa-companion/hosts/`, e.g.
    `frontend/src/cockpit` -> `vendor/aa-companion/hosts/cockpit`. The
    standalone `client` unit lands at `vendor/aa-companion/client`, one
    directory rather than the pair's `middleware/` layout, since a consumer
    taking it runs its own backend.
    """
    if unit == "client":
        return f"{VENDOR_PREFIX}/client"
    if unit == "middleware" and source == "replay/service":
        return f"{VENDOR_PREFIX}/middleware/replay"
    if unit == "hosts":
        name = source.rsplit("/", 1)[-1]
        return f"{VENDOR_PREFIX}/hosts/{name}"
    return f"{VENDOR_PREFIX}/{source}"


# --------------------------------------------------------------------------
# Manifest (hand-rolled TOML: reading via tomllib, writing our own exact
# schema so we never need a TOML-writing dependency)
# --------------------------------------------------------------------------


def read_manifest(manifest_path: Path) -> dict:
    import tomllib  # deferred: 3.11+, only needed once a command actually runs

    if not manifest_path.exists():
        raise die(f"missing manifest: {manifest_path}")
    with manifest_path.open("rb") as fh:
        data = tomllib.load(fh)
    section = data.get("aa-companion")
    if section is None:
        raise die(f"manifest missing [aa-companion] table: {manifest_path}")
    for required in ("upstream", "units"):
        if required not in section:
            raise die(
                f"manifest missing '{required}' in [aa-companion]: {manifest_path}"
            )
    return {
        "upstream": section["upstream"],
        "commit": section.get("commit", "") or "",
        "units": list(section["units"]),
        "package": section.get("package", "") or "",
        "paths": dict(data.get("paths", {})),
    }


def render_manifest(manifest: dict) -> str:
    lines = ["[aa-companion]"]
    lines.append(f'upstream = "{manifest["upstream"]}"')
    lines.append(f'commit = "{manifest.get("commit", "")}"')
    units_csv = ", ".join(f'"{u}"' for u in manifest["units"])
    lines.append(f"units = [{units_csv}]")
    lines.append(f'package = "{manifest.get("package", "")}"')
    lines.append("")
    lines.append("[paths]")
    for source in sorted(manifest["paths"]):
        lines.append(f'"{source}" = "{manifest["paths"][source]}"')
    return "\n".join(lines) + "\n"


def write_manifest(manifest_path: Path, manifest: dict) -> None:
    manifest_path.write_text(render_manifest(manifest), encoding="utf-8")


def validate_manifest_units(manifest: dict) -> None:
    unknown = sorted(set(manifest["units"]) - set(ALL_UNITS))
    if unknown:
        raise die(f"unknown unit(s) named in manifest 'units': {unknown}")
    units = set(manifest["units"])
    for full, replay in (("middleware", "replay"), ("hosts", "replay-hosts")):
        if {full, replay} <= units:
            raise die(f"overlapping full/replay units: {full} and {replay}")
    if {"middleware", "client"} <= units:
        raise die(
            "overlapping units: middleware and client both carry "
            "middleware/client; take 'middleware' for the gateway pair, "
            "'client' for the Kit alone"
        )


def validate_manifest_paths(manifest: dict) -> None:
    known_sources = {
        source for unit in manifest["units"] for source in UNIT_SOURCES.get(unit, ())
    }
    unknown = sorted(set(manifest["paths"]) - known_sources)
    if unknown:
        raise die(
            "manifest [paths] names source(s) not part of its declared units: "
            f"{unknown}"
        )
    destinations = []
    for source, destination in manifest["paths"].items():
        path = Path(destination)
        if (
            path.is_absolute()
            or ".." in path.parts
            or not path.parts
            or path == Path(".")
        ):
            raise die(f"unsafe vendor destination for {source}: {destination}")
        for other_source, other in destinations:
            if path == other or path in other.parents or other in path.parents:
                raise die(
                    f"overlapping vendor destinations: {source} and {other_source}"
                )
        destinations.append((source, path))


# --------------------------------------------------------------------------
# git
# --------------------------------------------------------------------------


def run_git(args: list, cwd: Path) -> str:
    result = subprocess.run(
        ["git", *args], cwd=str(cwd), capture_output=True, text=True
    )
    if result.returncode != 0:
        raise die(f"git {' '.join(args)} failed in {cwd}: {result.stderr.strip()}")
    return result.stdout


def git_head(repo: Path) -> str:
    return run_git(["rev-parse", "HEAD"], cwd=repo).strip()


def git_origin_url(repo: Path) -> str:
    return run_git(["remote", "get-url", "origin"], cwd=repo).strip()


def archive_commit_into(repo: Path, commit: str, dest: Path) -> None:
    proc = subprocess.run(
        ["git", "archive", commit], cwd=str(repo), capture_output=True
    )
    if proc.returncode != 0:
        raise die(
            f"git archive {commit} failed in {repo}: {proc.stderr.decode(errors='replace').strip()}"
        )
    tar = subprocess.run(
        ["tar", "-x", "-C", str(dest)], input=proc.stdout, capture_output=True
    )
    if tar.returncode != 0:
        raise die(
            f"extracting archive of {commit} failed: {tar.stderr.decode(errors='replace').strip()}"
        )


def required_unit_sources(archive: Path, unit: str) -> tuple[str, ...]:
    """Older full-runtime pins predate the separate Replay dependency."""
    sources = UNIT_SOURCES[unit]
    if unit == "middleware" and not (archive / "middleware/replay/pyproject.toml").is_file():
        return tuple(source for source in sources if source != "replay/service")
    return sources


# --------------------------------------------------------------------------
# Copy (sync writes; also used to materialize an archived commit for check)
# --------------------------------------------------------------------------


def _replace(path: Path) -> None:
    if path.exists():
        if path.is_dir():
            shutil.rmtree(path)
        else:
            path.unlink()


def copy_artifact(
    src_root: Path, dest_root: Path, name: str, optional: bool = False
) -> None:
    src = src_root / name
    dest = dest_root / name
    if not src.exists():
        if not optional:
            raise die(f"missing source artifact in this checkout: {src}")
        # The pin does not carry it, so neither does the copy.
        _replace(dest)
        return
    _replace(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    if src.is_dir():
        shutil.copytree(src, dest, ignore=shutil.ignore_patterns(*EXCLUDED_DIR_NAMES))
    else:
        shutil.copy2(src, dest)


def distribution_source(repo_root: Path, name: str) -> str:
    """New checkouts use repo-tooling; previously pinned archives retain scripts."""
    current = Path("repo-tooling/distribution") / name
    return str(current if (repo_root / current).is_file() else Path("scripts") / name)


def copy_replay_source(
    repo_root: Path, consumer_path: Path, source: str, dest: str
) -> None:
    """Materialize a supported minimal distribution, never trim a full install."""
    dest_root = consumer_path / dest
    files: list[tuple[str, str]] = []
    if source == "replay/client":
        package_source = distribution_source(repo_root, "replay-client-package.json")
        files.append((package_source, "package.json"))
        provenance = "middleware/client/companion-kit.source.json"
        if (repo_root / provenance).is_file():
            files.append((provenance, "companion-kit.source.json"))
        files.extend(
            (f"middleware/client/src/core/{name}", f"src/core/{name}")
            for name in REPLAY_CLIENT_CORE
        )
        # Older pins predate the shared binding and keep their archived exports.
        package_path = repo_root / package_source
        if not package_path.is_file():
            raise die(f"missing replay source artifact in archived source: {package_path}")
        package = json.loads(package_path.read_text())
        if "./assistant-ui/state" in package["exports"]:
            files.extend(
                (f"middleware/client/src/assistant-ui/{name}", f"src/assistant-ui/{name}")
                for name in ("state.ts", "stream-adapter.ts")
            )
        for folder in ("replay", "uim"):
            files.extend(
                (
                    str(path.relative_to(repo_root)),
                    str(path.relative_to(repo_root / "middleware/client")),
                )
                for path in sorted(
                    (repo_root / f"middleware/client/src/{folder}").glob("*.ts")
                )
            )
    elif source == "replay/models":
        files.append((distribution_source(repo_root, "replay-models-pyproject.toml"), "pyproject.toml"))
        for package in ("", "/events", "/calls"):
            files.append(
                (
                    distribution_source(repo_root, "replay-python-init.py"),
                    f"src/companion_gateway{package}/__init__.py",
                )
            )
        for model in ("events/models.py", "calls/recording.py"):
            files.append(
                (
                    f"middleware/gateway/src/companion_gateway/{model}",
                    f"src/companion_gateway/{model}",
                )
            )
    elif source == "replay/service":
        files.append((distribution_source(repo_root, "replay-service-pyproject.toml"), "pyproject.toml"))
        files.append(("middleware/replay/src/companion_replay/py.typed", "src/companion_replay/py.typed"))
        for artifact in ("README.md", "uv.lock"):
            files.append((f"middleware/replay/{artifact}", artifact))
        service_root = repo_root / "middleware/replay"
        for path in sorted((service_root / "src").rglob("*.py")):
            files.append((str(path.relative_to(repo_root)), str(path.relative_to(service_root))))
        for model in ("events/models.py", "calls/recording.py"):
            files.append(
                (
                    f"middleware/gateway/src/companion_gateway/{model}",
                    f"src/companion_replay/_canonical/companion_gateway/{model}",
                )
            )
        catalog_root = repo_root / "middleware/replay/recording-shapes"
        if not catalog_root.is_dir():
            # Old pins keep their original source layout.
            catalog_root = repo_root / "library/recording-shapes"
        for path in sorted(catalog_root.rglob("*")):
            if path.is_file() and not _is_excluded(path.relative_to(catalog_root)):
                files.append(
                    (
                        str(path.relative_to(repo_root)),
                        f"src/companion_replay/_library/recording-shapes/{path.relative_to(catalog_root)}",
                    )
                )
        if not (service_root / "src/companion_replay/app.py").is_file():
            raise die("missing replay service source in archived source")
        if not (catalog_root / "catalog.json").is_file():
            raise die("missing replay catalog in archived source")
    elif source == "replay/hosts":
        manifest_path = repo_root / distribution_source(repo_root, "replay-hosts-files.json")
        if not manifest_path.is_file():
            raise die(
                f"missing replay host closure in archived source: {manifest_path}"
            )
        manifest = json.loads(manifest_path.read_text())
        for name in manifest["files"]:
            path = Path(name)
            if (
                path.is_absolute()
                or ".." in path.parts
                or not name.startswith("frontend/")
            ):
                raise die(f"invalid replay host source: {name}")
            files.append((name, str(path.relative_to("frontend"))))
        # Contract docs ship inside the unit: the consumer's copy is the
        # contract of the commit it pinned, and check reports drift on it the
        # same way it reports code drift.
        for name in manifest.get("docs", []):
            path = Path(name)
            if (
                path.is_absolute()
                or ".." in path.parts
                or not name.startswith("docs/requirements/")
                or path.suffix != ".md"
            ):
                raise die(f"invalid replay host contract doc: {name}")
            files.append((name, f"contract/{path.name}"))
    for origin, _ in files:
        if not (repo_root / origin).is_file():
            raise die(f"missing replay source artifact in archived source: {origin}")
    # Preflight all artifacts before replacing the destination.
    _replace(dest_root)
    for origin, target in files:
        output = dest_root / target
        output.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(repo_root / origin, output)


def source_directory(repo_root: Path, source: str) -> Path:
    """Resolve stable manifest names against the layout at the selected pin."""
    if source == "library":
        for directory in ("demo-build/reusable-assets", "demo-build/library"):
            if (repo_root / directory).is_dir():
                return repo_root / directory
    return repo_root / source


def resolved_source(repo_root: Path, source: str, scratch: Path) -> Path:
    """Return a comparable full unit tree for an archived source."""
    if source not in REPLAY_SOURCES:
        return source_directory(repo_root, source)
    copy_replay_source(repo_root, scratch, source, source)
    return scratch / source


def copy_source(repo_root: Path, consumer_path: Path, source: str, dest: str) -> None:
    """Copy `source`'s artifact set from `repo_root` into the consumer.

    `repo_root` is a directory laid out like this repo's root -- either
    this checkout itself, or a `git archive` extraction of one of its
    commits (`sync` always passes the latter, so what's vendored always
    matches the commit the manifest records).
    """
    if source in REPLAY_SOURCES:
        copy_replay_source(repo_root, consumer_path, source, dest)
        return
    src_root = source_directory(repo_root, source)
    if not src_root.exists():
        raise die(f"missing source path in this checkout: {src_root}")
    dest_root = consumer_path / dest
    artifacts = source_artifacts(src_root, source)
    if artifacts is None:
        _replace(dest_root)
        dest_root.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(
            src_root, dest_root, ignore=shutil.ignore_patterns(*EXCLUDED_DIR_NAMES)
        )
    else:
        optional = OPTIONAL_ARTIFACTS.get(source, frozenset())
        for artifact in artifacts:
            copy_artifact(src_root, dest_root, artifact, artifact in optional)
        for relpath in console_only_files(src_root, source):
            (dest_root / relpath).unlink(missing_ok=True)


# --------------------------------------------------------------------------
# Diff (shared by sync's pre-flight local-edit check and by check)
# --------------------------------------------------------------------------


def _is_excluded(relpath: Path) -> bool:
    return any(part in EXCLUDED_DIR_NAMES for part in relpath.parts)


def diff_tree(expected: Path, actual: Path) -> list:
    """Compare an expected path against its actual counterpart.

    Either side may be a single file or a directory. Returns a list of
    (relpath, status): relpath is `""` when both sides are bare files,
    status one of "differing", "missing", "extra". Excluded directory
    names (node_modules, .venv, __pycache__, packages) never count.
    """
    expected_is_dir = expected.is_dir()
    actual_is_dir = actual.is_dir()

    if not expected_is_dir and not actual_is_dir:
        if not expected.exists() and not actual.exists():
            return []
        if not actual.exists():
            return [("", "missing")]
        if not expected.exists():
            return [("", "extra")]
        if expected.read_bytes() != actual.read_bytes():
            return [("", "differing")]
        return []

    results = []
    if expected.exists():
        for f in sorted(
            p
            for p in expected.rglob("*")
            if p.is_file() and not _is_excluded(p.relative_to(expected))
        ):
            rel = f.relative_to(expected)
            af = actual / rel
            if not af.exists():
                results.append((str(rel), "missing"))
            elif f.read_bytes() != af.read_bytes():
                results.append((str(rel), "differing"))
    if actual.exists():
        for f in sorted(
            p
            for p in actual.rglob("*")
            if p.is_file() and not _is_excluded(p.relative_to(actual))
        ):
            rel = f.relative_to(actual)
            if not (expected / rel).exists():
                results.append((str(rel), "extra"))
    return results


def diff_paths(
    expected_base: Path, actual_base: Path, source: str, label_prefix: str
) -> list:
    """Diff `source`'s artifact set between two already-resolved base dirs.

    `expected_base` / `actual_base` are the two roots that would each
    directly contain `source`'s artifacts (or `source` itself, whole, when
    it has no artifact allowlist). Returned paths are labeled with
    `label_prefix` (a consumer-relative dest, or the bare `source`,
    depending on what the caller is comparing).
    """
    artifacts = source_artifacts(expected_base, source, actual_base)
    results = []
    if artifacts is None:
        for rel, status in diff_tree(expected_base, actual_base):
            path = label_prefix if not rel else f"{label_prefix}/{rel}"
            results.append((path, status))
    else:
        console_only = console_only_files(expected_base, source)
        for artifact in artifacts:
            for rel, status in diff_tree(
                expected_base / artifact, actual_base / artifact
            ):
                if (f"{artifact}/{rel}" if rel else artifact) in console_only:
                    continue
                base_label = f"{label_prefix}/{artifact}"
                path = base_label if not rel else f"{base_label}/{rel}"
                results.append((path, status))
    return results


def collect_local_edits(this_repo: Path, consumer_path: Path, manifest: dict) -> list:
    """Files under vendored paths that differ from the pinned commit's tree.

    Only paths the consumer has actually vendored (dest exists) are
    considered -- a path never synced yet is not an "edit".
    """
    pinned = manifest["commit"]
    if not pinned:
        return []
    edits = []
    with tempfile.TemporaryDirectory(prefix="aa-companion-vendor-") as tmp_str:
        tmp = Path(tmp_str)
        archive_commit_into(this_repo, pinned, tmp)
        for source, dest in manifest["paths"].items():
            dest_root = consumer_path / dest
            if not dest_root.exists():
                continue
            expected = resolved_source(tmp, source, tmp / "materialized")
            edits.extend(diff_paths(expected, dest_root, source, dest))
    return edits


# --------------------------------------------------------------------------
# init
# --------------------------------------------------------------------------


def cmd_init(args: argparse.Namespace) -> int:
    this_repo = this_repo_root()
    consumer_path = Path(args.consumer).resolve()
    manifest_path = consumer_path / MANIFEST_NAME
    if manifest_path.exists():
        raise die(f"manifest already exists, refusing to overwrite: {manifest_path}")

    units_csv = args.units if args.units is not None else ",".join(DEFAULT_UNITS)
    units = sorted({u.strip() for u in units_csv.split(",") if u.strip()})
    unknown = sorted(set(units) - set(ALL_UNITS))
    if unknown:
        raise die(f"unknown unit(s): {unknown}; known units: {list(ALL_UNITS)}")

    upstream = git_origin_url(this_repo)
    commit = git_head(this_repo)

    paths = {}
    with tempfile.TemporaryDirectory(prefix="aa-companion-init-") as directory:
        archive = Path(directory)
        archive_commit_into(this_repo, commit, archive)
        for unit in units:
            for source in required_unit_sources(archive, unit):
                paths[source] = default_dest(unit, source)

    manifest = {
        "upstream": upstream,
        "commit": commit,
        "units": units,
        "package": "",
        "paths": paths,
    }
    validate_manifest_units(manifest)
    validate_manifest_paths(manifest)
    consumer_path.mkdir(parents=True, exist_ok=True)
    write_manifest(manifest_path, manifest)
    print(f"wrote {manifest_path}")
    print(f"units: {', '.join(units)}")
    print("fill in [aa-companion].package with your own package id before syncing")
    return 0


# --------------------------------------------------------------------------
# sync
# --------------------------------------------------------------------------


def cmd_sync(args: argparse.Namespace) -> int:
    this_repo = this_repo_root()
    consumer_path = Path(args.consumer).resolve()
    manifest_path = consumer_path / MANIFEST_NAME
    manifest = read_manifest(manifest_path)
    validate_manifest_units(manifest)
    validate_manifest_paths(manifest)

    if not args.force:
        edits = collect_local_edits(this_repo, consumer_path, manifest)
        if edits:
            lines = "\n".join(f"  {status}: {path}" for path, status in sorted(edits))
            raise die(
                "consumer has local edits under vendored paths since its last sync; "
                "rerun with --force to overwrite them:\n" + lines
            )

    # Vendored from a git archive of HEAD, not the live working tree: this
    # repo routinely carries other workers' in-flight (uncommitted) edits
    # under middleware/, frontend/, library/ -- sourcing from the working
    # tree would vendor content the recorded commit doesn't actually
    # describe, and would make `check` (which always diffs commit
    # archives) see phantom drift against a perfectly fresh sync.
    head = git_head(this_repo)
    with tempfile.TemporaryDirectory(prefix="aa-companion-sync-") as tmp_str:
        tmp = Path(tmp_str)
        archive_commit_into(this_repo, head, tmp)
        # Upgrade an older full unit without leaving its new local dependency
        # behind. Respect an existing custom gateway destination and refuse to
        # overwrite an unrelated directory when adding the dependency.
        if (
            "middleware" in manifest["units"]
            and "replay/service" in required_unit_sources(tmp, "middleware")
            and "replay/service" not in manifest["paths"]
        ):
            gateway_dest = manifest["paths"].get("middleware/gateway", default_dest("middleware", "middleware/gateway"))
            service_dest = str(Path(gateway_dest).parent / "replay")
            if (consumer_path / service_dest).exists():
                raise die(f"new Replay dependency destination already exists: {service_dest}")
            manifest["paths"]["replay/service"] = service_dest
            validate_manifest_paths(manifest)
        for source, dest in manifest["paths"].items():
            copy_source(tmp, consumer_path, source, dest)

    manifest["commit"] = head
    write_manifest(manifest_path, manifest)

    print(f"synced at {manifest['commit']}")
    for source in sorted(manifest["paths"]):
        print(f"  {source} -> {manifest['paths'][source]}")
    return 0


# --------------------------------------------------------------------------
# check
# --------------------------------------------------------------------------


def cmd_check(args: argparse.Namespace) -> int:
    this_repo = this_repo_root()
    consumer_path = Path(args.consumer).resolve()
    manifest = read_manifest(consumer_path / MANIFEST_NAME)
    validate_manifest_units(manifest)
    validate_manifest_paths(manifest)

    pinned = manifest["commit"]
    if not pinned:
        raise die(
            f"manifest has no recorded commit, run 'sync' first: {consumer_path / MANIFEST_NAME}"
        )
    head = git_head(this_repo)

    upstream_changes = []
    consumer_edits = []
    with (
        tempfile.TemporaryDirectory(prefix="aa-companion-check-pin-") as tp,
        tempfile.TemporaryDirectory(prefix="aa-companion-check-head-") as th,
    ):
        tmp_pinned = Path(tp)
        tmp_head = Path(th)
        archive_commit_into(this_repo, pinned, tmp_pinned)
        if head != pinned:
            archive_commit_into(this_repo, head, tmp_head)
        else:
            tmp_head = tmp_pinned

        for source, dest in sorted(manifest["paths"].items()):
            pinned_source = resolved_source(
                tmp_pinned, source, tmp_pinned / "materialized"
            )
            head_source = resolved_source(
                tmp_head, source, tmp_head / "materialized-head"
            )
            upstream_changes.extend(
                diff_paths(pinned_source, head_source, source, source)
            )
            dest_root = consumer_path / dest
            if dest_root.exists():
                consumer_edits.extend(
                    diff_paths(pinned_source, dest_root, source, dest)
                )
            else:
                consumer_edits.append((dest, "missing"))

    print(f"check: pinned {pinned}, upstream HEAD {head}")
    if upstream_changes:
        print("files changed here since the pin:")
        for path, status in sorted(upstream_changes):
            print(f"  {status}: {path}")
    else:
        print("files changed here since the pin: none")

    if consumer_edits:
        print("files edited in the consumer (drift):")
        for path, status in sorted(consumer_edits):
            print(f"  {status}: {path}")
    else:
        print("files edited in the consumer (drift): none")

    return 1 if consumer_edits else 0


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="vendor.py",
        description=(
            "Vendor the Agent Assist companion middleware and design library into "
            "a consumer repo. No network, no pushing; writes only the consumer's "
            "vendored paths and its manifest."
        ),
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser(
        "init", help="write a consumer's aa-companion.toml manifest"
    )
    p_init.add_argument(
        "--consumer", required=True, help="path to the consumer repo root"
    )
    p_init.add_argument(
        "--units",
        default=None,
        help=(
            f"comma-separated units to vendor; defaults to {','.join(DEFAULT_UNITS)}; "
            "client (the Kit alone) and replay/replay-hosts are explicit alternatives"
        ),
    )
    p_init.set_defaults(func=cmd_init)

    p_sync = sub.add_parser(
        "sync", help="vendor the units named in the consumer's manifest"
    )
    p_sync.add_argument(
        "--consumer", required=True, help="path to the consumer repo root"
    )
    p_sync.add_argument(
        "--force",
        action="store_true",
        help="overwrite even if the consumer has local edits under vendored paths",
    )
    p_sync.set_defaults(func=cmd_sync)

    p_check = sub.add_parser(
        "check",
        help="diff the consumer's vendored tree against its manifest's pin and HEAD",
    )
    p_check.add_argument(
        "--consumer", required=True, help="path to the consumer repo root"
    )
    p_check.set_defaults(func=cmd_check)

    return parser


def main(argv: list) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except VendorError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
