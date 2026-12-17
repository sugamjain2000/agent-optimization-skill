#!/usr/bin/env python3
"""Create gitignored local developer settings without touching checked-in console.config.toml.

Writes:
  - `.env.local` (0600): CONSOLE_CONFIG, CONSOLE_SESSION_SIGNING_KEY, UIM_NOTIFIER_SECRET,
    optional GOOGLE_CLOUD_PROJECT, and optional CONSOLE_PROVIDER_PULL_SUBSCRIPTIONS.
  - `console.config.local.toml`: derived from `configs/local-dev.example.toml` with optional
    [provider] project, location, and conversation_profile_id populated.

Checked-in `console.config.toml` remains on `memory` storage with paired mode disabled.
"""

from __future__ import annotations

import argparse
import os
import re
import secrets
import shlex
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
TEMPLATE_CONFIG = REPO_ROOT / "configs" / "local-dev.example.toml"
LOCAL_CONFIG = REPO_ROOT / "console.config.local.toml"
LOCAL_ENV = REPO_ROOT / ".env.local"

PROJECT_ID_RE = re.compile(r"^(?:[a-z0-9.-]+:)?[a-z][a-z0-9-]{4,28}[a-z0-9]$")


def validate_project_id(project: str) -> str:
    cleaned = project.strip()
    if cleaned and not PROJECT_ID_RE.fullmatch(cleaned):
        raise ValueError(f"Invalid Google Cloud project ID: {project!r}")
    return cleaned


def render_local_toml(
    template_text: str,
    *,
    project: str = "",
    location: str = "us",
    conversation_profile_id: str = "",
) -> str:
    text = template_text
    text = re.sub(
        r'(?m)^project\s*=\s*""$',
        f'project = "{project}"',
        text,
        count=1,
    )
    text = re.sub(
        r'(?m)^location\s*=\s*"[^"]*"$',
        f'location = "{location}"',
        text,
        count=1,
    )
    text = re.sub(
        r'(?m)^conversation_profile_id\s*=\s*""$',
        f'conversation_profile_id = "{conversation_profile_id}"',
        text,
        count=1,
    )
    return text


def write_private_file(destination: Path, body: str) -> None:
    destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    os.fchmod(fd, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(body)


def configure_local(
    *,
    root: Path = REPO_ROOT,
    project: str = "",
    location: str = "us",
    conversation_profile_id: str = "",
    pull_subscriptions: str = "",
    force: bool = False,
) -> tuple[Path, Path]:
    clean_project = validate_project_id(project)
    env_path = root / ".env.local"
    toml_path = root / "console.config.local.toml"
    template_path = root / "configs" / "local-dev.example.toml"

    if (env_path.exists() or toml_path.exists()) and not force:
        raise FileExistsError(
            "Local config already exists (.env.local or console.config.local.toml); pass --force to overwrite."
        )

    rendered_toml = render_local_toml(
        template_path.read_text(encoding="utf-8"),
        project=clean_project,
        location=location.strip() or "us",
        conversation_profile_id=conversation_profile_id.strip(),
    )
    write_private_file(toml_path, rendered_toml)

    env_values: dict[str, str] = {
        "CONSOLE_CONFIG": str(toml_path),
        "CONSOLE_SESSION_SIGNING_KEY": secrets.token_urlsafe(48),
        "UIM_NOTIFIER_SECRET": secrets.token_urlsafe(48),
        "GOOGLE_CLOUD_LOCATION": "global",
    }
    if clean_project:
        env_values["GOOGLE_CLOUD_PROJECT"] = clean_project
    if pull_subscriptions.strip():
        env_values["CONSOLE_PROVIDER_PULL_SUBSCRIPTIONS"] = pull_subscriptions.strip()

    env_lines = [
        "# Local Agent Assist Demo Console settings; gitignored — never commit.",
        *(f"export {key}={shlex.quote(val)}" for key, val in env_values.items()),
        "",
    ]
    write_private_file(env_path, "\n".join(env_lines))
    return toml_path, env_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", default="", help="Optional GCP project ID for [provider].project")
    parser.add_argument("--location", default="us", help="Dialogflow/Companion location (default: us)")
    parser.add_argument("--conversation-profile-id", default="", help="Conversation profile ID")
    parser.add_argument(
        "--pull-subscriptions",
        default="",
        help="Optional comma-separated Pub/Sub pull subscriptions for local dev",
    )
    parser.add_argument("--non-interactive", action="store_true", help="Run without interactive prompts")
    parser.add_argument("--force", action="store_true", help="Overwrite existing local config files")
    args = parser.parse_args(argv)

    try:
        toml_path, env_path = configure_local(
            project=args.project,
            location=args.location,
            conversation_profile_id=args.conversation_profile_id,
            pull_subscriptions=args.pull_subscriptions,
            force=args.force,
        )
    except (ValueError, FileExistsError, OSError) as exc:
        raise SystemExit(f"configure_local: {exc}") from exc

    print(f"Wrote {toml_path.relative_to(REPO_ROOT)} and {env_path.relative_to(REPO_ROOT)}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
