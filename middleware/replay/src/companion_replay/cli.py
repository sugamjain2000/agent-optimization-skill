"""Explicit local Replay configuration; no live settings or provider credentials."""

import argparse
import json
from collections.abc import Sequence
from pathlib import Path

import uvicorn
from pydantic import ValidationError

from companion_replay.app import create_app
from companion_replay.authoring import check_story
from companion_replay.package import ReplayConfig, load_replay_library, safe_model_error


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Serve a selected Companion Replay pack.")
    selection = parser.add_mutually_exclusive_group(required=True)
    selection.add_argument("--pack", type=Path, help="Selected pack directory containing manifest.json")
    selection.add_argument(
        "--library", type=Path, help="Explicit replay library JSON with confined pack paths"
    )
    parser.add_argument("--catalog", type=Path, help="Explicit shape catalog; defaults to packaged library")
    parser.add_argument(
        "--contract-root", type=Path, help="Explicit canonical DTO source root; defaults to packaged DTOs"
    )
    parser.add_argument(
        "--static-dir", type=Path, help="Built Replay frontend directory containing replay.html"
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8182)
    parser.add_argument(
        "--check",
        action="store_true",
        help="Validate selected inputs and print artifact identity without starting a server",
    )
    parser.add_argument(
        "--check-story",
        action="store_true",
        help="Check declared source use and optional story headings; no narrative grading",
    )
    args = parser.parse_args(argv)
    config = ReplayConfig(
        pack=args.pack,
        library=args.library,
        contract_root=args.contract_root,
        catalog=args.catalog,
        static_dir=args.static_dir,
    )
    try:
        if args.check_story:
            check_story(config)
        if args.check:
            library = load_replay_library(config)
            artifact = library.default
            print(
                json.dumps(
                    {
                        "packageId": artifact.package_id,
                        "demos": len(library.artifacts),
                        "replayId": artifact.replay_id,
                        "artifactId": artifact.artifact_id,
                        "events": artifact.event_count,
                        "checkpoints": artifact.checkpoint_count,
                    }
                )
            )
            return
        app = create_app(config)
    except ValidationError as error:
        parser.exit(2, f"Companion Replay: {safe_model_error(error, Path('authoring'))}\n")
    except (ValueError, OSError) as error:
        parser.exit(2, f"Companion Replay: {error}\n")
    uvicorn.run(app, host=args.host, port=args.port, workers=1)


if __name__ == "__main__":
    main()
