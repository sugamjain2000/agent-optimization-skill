#!/usr/bin/env python3
"""Hard blocking repository gate rejecting legacy Gemini 1.x / 2.0 / 2.5 model literals.

Enforces zero usage of retired/legacy `gemini-1.*`, `gemini-2.0*`, or `gemini-2.5*`
model IDs across tracked source, tests, configs, verification scripts, evals,
specs, and guides. All developer-selectable Gemini 3.x / 4 calls in this repository
(Post-Call QA Judge, GDC-010 real-time translation relay, GDC-012 caller TTS) must
target current non-legacy models on `location="global"`.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
MAX_LINE_LEN = 2000

LEGACY_GEMINI_MODEL_RE = re.compile(
    r"\bgemini-(?:1\.|2\.0|2\.5)[A-Za-z0-9._-]*",
    re.IGNORECASE,
)

# Excluded only for the scanner itself, its unit tests, historical empirical
# ASR notes, and upstream Dialogflow Summarization SaaS wire-response docs.
EXCLUDED_PATHS = frozenset(
    {
        "repo-tooling/checks/check_model_hygiene.py",
        "repo-tooling/checks/tests/test_check_model_hygiene.py",
        ".adlc/findings.md",
        "docs/reference/google-ui-modules/summary-and-feedback.md",
    }
)


def scan_text(text: str, path: str = "<memory>") -> list[str]:
    """Return human-readable violations for any legacy Gemini model literal in `text`."""
    norm = path.replace("\\", "/")
    if norm in EXCLUDED_PATHS:
        return []

    failures: list[str] = []
    for lineno, line in enumerate(text.splitlines(), start=1):
        if len(line) > MAX_LINE_LEN:
            continue
        for match in LEGACY_GEMINI_MODEL_RE.finditer(line):
            literal = match.group(0)
            failures.append(
                f"{norm}:{lineno}: legacy model literal {literal!r} is forbidden "
                f"(use current Gemini 3.x / 4 models such as 'gemini-3.8-flash' on location='global')"
            )
    return failures


def _tracked_files(root: Path) -> list[str]:
    tracked_res = subprocess.run(
        ["git", "-C", str(root), "ls-files"],
        capture_output=True,
        text=True,
        check=True,
    )
    untracked_res = subprocess.run(
        ["git", "-C", str(root), "ls-files", "--others", "--exclude-standard"],
        capture_output=True,
        text=True,
        check=True,
    )
    combined = {
        line.strip()
        for line in (tracked_res.stdout.splitlines() + untracked_res.stdout.splitlines())
        if line.strip()
    }
    return sorted(combined)


def scan_repository(root: Path = REPO_ROOT) -> list[str]:
    """Scan all tracked and non-ignored untracked files in `root` for legacy Gemini models."""
    failures: list[str] = []
    for rel_path in _tracked_files(root):
        norm = rel_path.replace("\\", "/")
        if norm in EXCLUDED_PATHS:
            continue
        full_path = root / norm
        if not full_path.is_file():
            continue
        try:
            raw_bytes = full_path.read_bytes()
        except OSError:
            continue
        if b"\x00" in raw_bytes[:4096]:
            continue
        text = raw_bytes.decode("utf-8", errors="replace")
        failures.extend(scan_text(text, path=norm))
    return failures


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    verbose = "--verbose" in args or "-v" in args

    try:
        failures = scan_repository(REPO_ROOT)
    except (subprocess.CalledProcessError, FileNotFoundError):
        print("check_model_hygiene: not a git repository", file=sys.stderr)
        return 2

    if failures:
        print("Model hygiene check FAILED:\n", file=sys.stderr)
        for item in failures:
            print(f"  {item}", file=sys.stderr)
        print(
            f"\n{len(failures)} legacy Gemini model violation(s) found.",
            file=sys.stderr,
        )
        return 1

    if verbose:
        print("Model hygiene check passed (zero legacy gemini-1.x / 2.0 / 2.5 literals).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
