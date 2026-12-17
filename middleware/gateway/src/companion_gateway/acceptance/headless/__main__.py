"""Command-line entrypoint for one bounded headless Companion smoke."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from companion_gateway.acceptance.headless.client import RunnerRequestError
from companion_gateway.acceptance.headless.runner import RunnerConfig, run_scenario
from companion_gateway.acceptance.headless.scenario import load_scenario

_REPO_ROOT = Path(__file__).resolve().parents[6]
# companion-design-library L4: the neutral placeholder scenario moved to the
# first demo package's own scenario, rewritten to the declined-card golden
# path (demo-build/demo-example/02-spec/requirements.md).
_DEFAULT_SCENARIO = _REPO_ROOT / "demo-build/demo-example/04-review/scenarios" / "declined-card.json"


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Drive Caller and Agent seats through the BFF and require Companion events."
    )
    parser.add_argument("--scenario", type=Path, default=_DEFAULT_SCENARIO)
    parser.add_argument(
        "--origin",
        default=os.environ.get("CONSOLE_HEADLESS_ORIGIN", "http://127.0.0.1:8181"),
    )
    parser.add_argument(
        "--tenant-slug",
        default=os.environ.get("CONSOLE_HEADLESS_TENANT", "demo-tenant"),
    )
    parser.add_argument(
        "--room-slug",
        default=os.environ.get("CONSOLE_HEADLESS_ROOM", "demo-room"),
    )
    parser.add_argument("--deadline", type=float, default=45.0)
    parser.add_argument("--poll-interval", type=float, default=1.0)
    parser.add_argument(
        "--hermetic",
        action="store_true",
        help="Inject one synthetic provider push; accepted only on loopback test servers.",
    )
    parser.add_argument("--validate-only", action="store_true")
    parser.add_argument("--output", type=Path, help="Optional path for the redacted JSON report.")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.deadline <= 0 or args.poll_interval <= 0:
        print("deadline and poll interval must be positive", file=sys.stderr)
        return 2
    try:
        scenario = load_scenario(args.scenario)
    except (OSError, ValueError, json.JSONDecodeError) as error:
        print(f"scenario validation failed: {error}", file=sys.stderr)
        return 2
    if args.validate_only:
        print(f"valid scenario: {scenario['id']}")
        return 0

    try:
        result = run_scenario(
            scenario,
            RunnerConfig(
                origin=args.origin,
                tenant_slug=args.tenant_slug,
                room_slug=args.room_slug,
                deadline_seconds=args.deadline,
                poll_interval_seconds=args.poll_interval,
                hermetic=args.hermetic,
            ),
        )
    except RunnerRequestError as error:
        print(f"headless smoke failed safely: {error}", file=sys.stderr)
        return 2

    report = result.report()
    rendered = json.dumps(report, indent=2, sort_keys=True)
    print(rendered)
    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(f"{rendered}\n", encoding="utf-8")
    return 0 if result.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
