#!/usr/bin/env python3
"""3-layer public repository hygiene gate for agent-assist-demo-console.

Enforces zero leakage of internal Google corp identifiers, real customer
project/resource IDs, developer PII fallbacks, or credentials across git-tracked files:

  1. Layer 1 — Structural GCP Resource Regex:
     Matches `projects/<id>/locations/...` and fails unless `<id>` begins with
     an approved fictional/placeholder prefix (`cymbal-`, `example-`, `your-`,
     `test-`, `tenant-`, `project-`, `acme-`, `demo-`, `sample-`, `my-`,
     `neutral-`, `synthetic-`, `other-`, `private-`) or is a template/neutral
     placeholder (`{project}`, `<project>`, `${...}`, `...`, `*`, `PROJECT_ID`).
  2. Layer 2 — Tracked File Path Denylist:
     Fails if any `.env` (other than `.env.example`), `*.sa.json`,
     `*-credentials.json`, or `tenant.local.*` is tracked in git.
  3. Layer 3 — Content, Frontend PII Fallback, Local Config & Environment Denylist:
     Fails on `.corp.google.com`, `@google.com` in any non-Markdown runtime file,
     hardcoded non-fictional (non-555) phone numbers in `frontend/src/` fallbacks,
     private key PEM headers (`BEGIN PRIVATE KEY`, `BEGIN RSA PRIVATE KEY`),
     local non-fictional brand configs, or any comma-separated token in
     `AA_HYGIENE_DENYLIST`.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from collections.abc import Iterable
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
MAX_LINE_LEN = 2000

ALLOWED_PROJECT_PREFIXES = (
    "cymbal-",
    "example-",
    "your-",
    "test-",
    "tenant-",
    "project-",
    "acme-",
    "demo-",
    "sample-",
    "my-",
    "neutral-",
    "synthetic-",
    "other-",
    "private-",
)

ALLOWED_EXACT_PROJECT_IDS = frozenset(
    {
        "cymbal",
        "example",
        "test",
        "tenant",
        "project",
        "acme",
        "demo",
        "sample",
        "neutral",
        "other",
        "private",
        "replay",
        "console",
        "live",
        "secret",
        "secret-review-value",
        "sentinel",
        "p",
        "p1",
        "project_id",
        "your_project_id",
        "your-project-id",
        "gcp_project",
        "...",
        "*",
        "_",
    }
)

GCP_PROJECT_PATH_RE = re.compile(
    r"\bprojects/([A-Za-z0-9_.\-:{}<>$\[\]*]+)/locations/"
)

TRACKED_FILE_DENY_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "tracked .env file (only .env.example is permitted)",
        re.compile(r"(^|/)\.env($|\.(?!example$))"),
    ),
    (
        "tracked service-account key (*.sa.json)",
        re.compile(r"(^|/)[^/]+\.sa\.json$"),
    ),
    (
        "tracked credentials file (*-credentials.json)",
        re.compile(r"(^|/)([^/]+-)?credentials\.json$"),
    ),
    (
        "tracked local tenant override (tenant.local.*)",
        re.compile(r"(^|/)tenant\.local\.[^/]+$"),
    ),
)

CORP_DOMAIN_RE = re.compile(r"\.corp\.google\.com\b", re.IGNORECASE)
GOOGLE_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+\-]+@google\.com\b", re.IGNORECASE)
PRIVATE_KEY_RE = re.compile(
    r"BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY",
    re.IGNORECASE,
)

# Catches hardcoded phone literals in frontend fallback/default props or ?? expressions
# unless they use the reserved fictional NANP 555 exchange (e.g. 555-0100..555-0199).
FRONTEND_PHONE_CANDIDATE_RE = re.compile(
    r"""(?:fallback|defaultPhone|phone(?:Number)?)\s*[:=]\s*["']([^"']+)["']"""
    r"""|\?\?\s*["'](\+?1?[\s().-]*\d{3}[\s().-]*\d{3}[\s().-]*\d{4})["']""",
    re.IGNORECASE,
)

EXCLUDED_SCAN_PATHS = frozenset(
    {
        "repo-tooling/checks/check_public_hygiene.py",
        "repo-tooling/checks/tests/test_check_public_hygiene.py",
        "middleware/gateway/src/companion_gateway/access/tenant.py",
        "middleware/gateway/tests/test_public_hygiene.py",
        "middleware/gateway/tests/test_tenant_isolation_and_rbac.py",
        "middleware/gateway/tests/test_tenant_auth_and_invites.py",
    }
)

EXCLUDED_EMAIL_SCAN_PATHS: frozenset[str] = frozenset()

EXCLUDED_SCAN_PREFIXES = (
    ".adlc/",
    "docs/",
)


def is_allowed_gcp_project_id(project_id: str, allowlist: set[str] | None = None) -> bool:
    """Return True if `project_id` in `projects/<id>/locations/...` is safe for public git."""
    cleaned = project_id.strip()
    if not cleaned:
        return True
    if allowlist and cleaned in allowlist:
        return True

    lower = cleaned.lower()
    if lower in ALLOWED_EXACT_PROJECT_IDS:
        return True
    if any(lower.startswith(prefix) for prefix in ALLOWED_PROJECT_PREFIXES):
        return True

    if (
        cleaned.startswith(("{", "<", "${", "[", "$", "%"))
        or cleaned.endswith(("}", ">", "]"))
        or "{" in cleaned
        or "<" in cleaned
        or "..." in cleaned
        or "*" in cleaned
    ):
        return True

    return cleaned.isupper() and all(ch.isalnum() or ch == "_" for ch in cleaned)


def is_non_fictional_phone_literal(raw_value: str) -> bool:
    """Return True when `raw_value` looks like a real 10/11-digit phone number (non-555 exchange)."""
    digits = "".join(ch for ch in raw_value if ch.isdigit())
    if len(digits) == 11 and digits.startswith("1"):
        digits = digits[1:]
    if len(digits) != 10:
        return False
    area_code, exchange = digits[:3], digits[3:6]
    # Reserved fictional NANP numbers use 555 in the central office exchange (or 555 area code).
    return not (exchange == "555" or area_code in {"555", "000"})


def check_tracked_paths(paths: Iterable[str]) -> list[str]:
    """Layer 2: verify no sensitive environment, credential, or local tenant files are tracked."""
    failures: list[str] = []
    for raw_path in paths:
        norm = raw_path.replace("\\", "/").strip()
        if not norm:
            continue
        for reason, pattern in TRACKED_FILE_DENY_PATTERNS:
            if pattern.search(norm):
                failures.append(f"{norm}: Layer 2 tracked-file violation: {reason}")
    return failures


def _env_denylist() -> list[str]:
    raw = os.environ.get("AA_HYGIENE_DENYLIST", "")
    return [t.strip() for t in raw.split(",") if t.strip()]


def _env_allowlist() -> set[str]:
    raw = os.environ.get("AA_HYGIENE_ALLOWLIST", "")
    return {t.strip() for t in raw.split(",") if t.strip()}


def _local_brand_denylist(root: Path) -> list[str]:
    """Discover non-fictional brand IDs in git-ignored `data/brands/*.json` if present."""
    terms: set[str] = set()
    brands_dir = root / "data" / "brands"
    if brands_dir.is_dir():
        for entry in brands_dir.iterdir():
            if entry.suffix == ".json":
                stem = entry.stem.strip().lower()
                if stem and "cymbal" not in stem.split("-"):
                    terms.add(stem)
    runtime_cfg = root / "data" / "runtime_config.json"
    if runtime_cfg.is_file():
        try:
            payload = json.loads(runtime_cfg.read_text(encoding="utf-8"))
            if isinstance(payload, dict):
                brand_id = str(payload.get("brand_id") or "").strip().lower()
                if brand_id and "cymbal" not in brand_id.split("-"):
                    terms.add(brand_id)
        except (OSError, ValueError):
            pass
    return sorted(terms)


def scan_text(
    text: str,
    path: str = "<memory>",
    extra_denylist: list[str] | None = None,
    allowlist: set[str] | None = None,
) -> list[str]:
    """Run Layer 1 and Layer 3 checks on `text` and return human-readable failure lines."""
    norm_path = path.replace("\\", "/")
    effective_allowlist = set(allowlist or ()) | _env_allowlist()
    deny_terms: list[str] = []
    for token in (_env_denylist() + list(extra_denylist or [])):
        cleaned = token.strip()
        if cleaned and cleaned not in effective_allowlist and cleaned not in deny_terms:
            deny_terms.append(cleaned)

    deny_patterns = [
        (
            term,
            re.compile(
                r"(?<![A-Za-z0-9])" + re.escape(term) + r"(?![A-Za-z0-9])",
                re.IGNORECASE,
            ),
        )
        for term in deny_terms
    ]

    is_markdown_doc = norm_path.endswith(".md") or norm_path in EXCLUDED_EMAIL_SCAN_PATHS
    is_frontend_runtime = norm_path.startswith("frontend/src/") and ".test." not in Path(norm_path).name
    failures: list[str] = []

    for lineno, line in enumerate(text.splitlines(), start=1):
        if len(line) > MAX_LINE_LEN:
            continue

        for match in GCP_PROJECT_PATH_RE.finditer(line):
            project_id = match.group(1)
            if not is_allowed_gcp_project_id(project_id, effective_allowlist):
                failures.append(
                    f"{path}:{lineno}: Layer 1 non-fictional GCP project ID {project_id!r} "
                    f"in resource path (use 'cymbal-*' or a '{{project}}' placeholder)"
                )

        if CORP_DOMAIN_RE.search(line):
            failures.append(
                f"{path}:{lineno}: Layer 3 internal '.corp.google.com' hostname detected"
            )

        if not is_markdown_doc and GOOGLE_EMAIL_RE.search(line):
            failures.append(
                f"{path}:{lineno}: Layer 3 internal '@google.com' email detected in runtime file"
            )

        if is_frontend_runtime:
            for phone_match in FRONTEND_PHONE_CANDIDATE_RE.finditer(line):
                candidate = phone_match.group(1) or phone_match.group(2) or ""
                if is_non_fictional_phone_literal(candidate):
                    failures.append(
                        f"{path}:{lineno}: Layer 3 hardcoded non-fictional fallback phone number "
                        f"{candidate!r} in frontend/src/ (use '—' or a 555-01xx fictional number)"
                    )

        if PRIVATE_KEY_RE.search(line):
            failures.append(
                f"{path}:{lineno}: Layer 3 private key block header detected"
            )

        for term, pattern in deny_patterns:
            if pattern.search(line):
                failures.append(
                    f"{path}:{lineno}: Layer 3 denylisted token {term!r} matched"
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


def scan_repository(
    root: Path = REPO_ROOT,
    extra_denylist: list[str] | None = None,
) -> list[str]:
    """Run all 3 public hygiene layers across git-tracked files in `root`."""
    tracked = _tracked_files(root)
    failures = check_tracked_paths(tracked)

    combined_denylist = _local_brand_denylist(root) + list(extra_denylist or [])
    allowlist = _env_allowlist()

    for rel_path in tracked:
        norm = rel_path.replace("\\", "/")
        if norm in EXCLUDED_SCAN_PATHS:
            continue
        if any(norm.startswith(prefix) for prefix in EXCLUDED_SCAN_PREFIXES):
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
        failures.extend(
            scan_text(
                text,
                path=norm,
                extra_denylist=combined_denylist,
                allowlist=allowlist,
            )
        )

    return failures


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    verbose = "--verbose" in args or "-v" in args

    try:
        failures = scan_repository(REPO_ROOT)
    except (subprocess.CalledProcessError, FileNotFoundError):
        print("check_public_hygiene: not a git repository", file=sys.stderr)
        return 2

    if failures:
        print("Public hygiene check FAILED:\n", file=sys.stderr)
        for item in failures:
            print(f"  {item}", file=sys.stderr)
        print(
            f"\n{len(failures)} hygiene violation(s) found.",
            file=sys.stderr,
        )
        return 1

    if verbose:
        print("Public hygiene check passed (all 3 layers clean).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
