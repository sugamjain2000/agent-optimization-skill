#!/usr/bin/env python3
"""Offline source line-count budgets and portable dependency boundaries for AA_REPO.

Enforces:
  1. Portable import boundaries across `frontend/src/{cockpit,state,baseline}`,
     `middleware/gateway/src/companion_gateway/provider_events/normalizer.py`, and
     `middleware/client/src/{core,uim}`.
  2. A 999-line hard cap on every repo-authored Python and TypeScript source file
     across `middleware/gateway/src`, `middleware/replay/src`, `frontend/src`,
     `repo-tooling`, `verify`, and `testing` (excluding tests, fixtures, generated
     `frontend/src/api/schema.d.ts`, vendored `frontend/src/design-system-gecx/`,
     and upstream-synced `middleware/client/`).

Pre-existing monoliths from `main` that already exceeded 999 lines before Wave 1
are tracked in `LEGACY_MONOLITH_ALLOWLIST`: they emit size advisories today, cannot
gain new members, and drop out automatically once split below 999 lines.
"""

from __future__ import annotations

import argparse
import ast
import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
HARD_CAP = 999
DEFAULT_ADVISORY_TARGET = 700

SCAN_ROOTS = (
    "middleware/gateway/src",
    "middleware/replay/src",
    "middleware/client/src",
    "frontend/src",
    "repo-tooling",
    "verify",
    "testing",
)

EXCLUDED_EXACT_PATHS = frozenset(
    {
        "frontend/src/api/schema.d.ts",
    }
)

EXCLUDED_DIR_PARTS = frozenset(
    {
        "tests",
        "fixtures",
        "__pycache__",
        "node_modules",
        "dist",
        "dist-replay",
        "results",
        "design-system-gecx",
    }
)

# Pre-Wave-1 files on `main` (ddf93cd) that already exceeded 999 lines.
# No new file may enter this set.
LEGACY_MONOLITH_ALLOWLIST = frozenset(
    {
        "frontend/src/hosts/paired/BackplaneView.tsx",
        "middleware/gateway/src/companion_gateway/access/tenant.py",
        "middleware/gateway/src/companion_gateway/calls/repository.py",
        "middleware/gateway/src/companion_gateway/calls/service.py",
        "middleware/gateway/src/companion_gateway/kit/repository.py",
        "middleware/gateway/src/companion_gateway/kit/service.py",
        "middleware/gateway/src/companion_gateway/media/registry.py",
        "middleware/gateway/src/companion_gateway/media/service.py",
        "middleware/gateway/src/companion_gateway/presenter/routes.py",
        "middleware/gateway/src/companion_gateway/provider/dialogflow.py",
        "middleware/gateway/src/companion_gateway/provider_events/normalizer.py",
        "middleware/gateway/src/companion_gateway/provider_events/repository.py",
        "middleware/gateway/src/companion_gateway/runtime/composition.py",
    }
)

FRONTEND_PORTABLE_HOST_IMPORT_RE = re.compile(r'from\s+["\']\.\.[^"\']*/(?:hosts|fixtures)/')
CLIENT_CORE_UIM_IMPORT_RE = re.compile(r'(?:\.\./uim|/uim/)')
CLIENT_UIM_CORE_OR_SYNTH_RE = re.compile(
    r"""(?:from\s+['"][^'"]*/core/|analyze-content-(?:requested|response-received))"""
)


def _python_imports(text: str) -> list[tuple[int, str]]:
    found: list[tuple[int, str]] = []
    tree = ast.parse(text)
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            found.append((node.lineno, node.module or ""))
        elif isinstance(node, ast.Import):
            for alias in node.names:
                found.append((node.lineno, alias.name))
    return found


def check_boundaries(root: Path = REPO_ROOT, *, strict_legacy: bool = False) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []

    for rel_root in SCAN_ROOTS:
        folder = root / rel_root
        if not folder.exists():
            continue
        for path in sorted(folder.rglob("*")):
            if not path.is_file() or path.suffix not in {".py", ".ts", ".tsx"}:
                continue
            rel = path.relative_to(root).as_posix()
            if rel in EXCLUDED_EXACT_PATHS:
                continue
            rel_parts = path.relative_to(folder).parts
            if any(part.startswith(".") or part in EXCLUDED_DIR_PARTS for part in rel_parts):
                continue
            if ".test." in path.name or path.name.startswith("test_"):
                continue

            text = path.read_text(encoding="utf-8", errors="replace")
            lines = text.splitlines()

            # 1. Portable import boundaries
            if rel.startswith(("frontend/src/cockpit/", "frontend/src/state/", "frontend/src/baseline/")):
                for lineno, line in enumerate(lines, start=1):
                    if FRONTEND_PORTABLE_HOST_IMPORT_RE.search(line):
                        errors.append(f"{rel}:{lineno}: portable source imports from hosts/ or fixtures/")
            elif rel == "middleware/gateway/src/companion_gateway/provider_events/normalizer.py":
                for lineno, mod_name in _python_imports(text):
                    if "companion_gateway.uim" in mod_name:
                        errors.append(f"{rel}:{lineno}: normalizer.py must not import companion_gateway.uim")
            elif rel.startswith("middleware/client/src/core/"):
                for lineno, line in enumerate(lines, start=1):
                    if CLIENT_CORE_UIM_IMPORT_RE.search(line):
                        errors.append(f"{rel}:{lineno}: middleware/client/src/core must not import uim")
            elif rel.startswith("middleware/client/src/uim/"):
                for lineno, line in enumerate(lines, start=1):
                    if CLIENT_UIM_CORE_OR_SYNTH_RE.search(line):
                        errors.append(
                            f"{rel}:{lineno}: middleware/client/src/uim must not import core or synthesize analyze-content events"
                        )

            # 2. Line-count budgets (upstream-synced middleware/client/ is receipt-pinned)
            if rel.startswith("middleware/client/"):
                continue
            target = 350 if rel.startswith("frontend/src/cockpit/") else DEFAULT_ADVISORY_TARGET
            count = len(lines)
            if count > HARD_CAP:
                if rel in LEGACY_MONOLITH_ALLOWLIST and not strict_legacy:
                    warnings.append(f"{rel}: {count} lines (legacy pre-Wave-1 monolith > {HARD_CAP})")
                else:
                    errors.append(f"{rel}: {count} lines (exceeds hard cap {HARD_CAP})")
            elif count >= target:
                warnings.append(f"{rel}: {count} lines (advisory target < {target})")

    return errors, warnings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=REPO_ROOT)
    parser.add_argument("--strict-legacy", action="store_true", help="Fail on legacy pre-Wave-1 >999-line files too")
    parser.add_argument("--quiet-warnings", action="store_true", help="Suppress advisory size warnings")
    args = parser.parse_args(argv)

    errors, warnings = check_boundaries(args.root.resolve(), strict_legacy=args.strict_legacy)
    if not args.quiet_warnings:
        for warning in warnings:
            print(f"warning: {warning}")
    if errors:
        raise SystemExit("\n".join(errors))
    print(
        f"source boundaries: portable imports and {HARD_CAP}-line hard cap passed "
        f"({len(warnings)} size advisories)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
