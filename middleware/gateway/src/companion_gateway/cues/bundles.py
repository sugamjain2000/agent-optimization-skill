"""Loader and registry for YAML Cue Bundles."""

from __future__ import annotations

from pathlib import Path

import yaml
from pydantic import ValidationError

from companion_gateway.cues.models import CueBundle

_BUNDLES_DIR = Path(__file__).parent / "bundles"


def load_builtin_cue_bundles(bundles_dir: Path | None = None) -> dict[str, CueBundle]:
    """Load and validate all YAML cue bundles from disk."""
    target_dir = bundles_dir or _BUNDLES_DIR
    bundles: dict[str, CueBundle] = {}
    if not target_dir.is_dir():
        return bundles

    for yaml_path in sorted(target_dir.glob("*.y*ml")):
        if yaml_path.name.startswith("_"):
            continue
        try:
            raw_content = yaml_path.read_text(encoding="utf-8")
            data = yaml.safe_load(raw_content)
        except yaml.YAMLError as error:
            raise ValueError(f"{yaml_path}: invalid YAML: {error}") from error
        if not isinstance(data, dict):
            continue
        try:
            bundle = CueBundle.model_validate(data)
        except ValidationError as error:
            raise ValueError(f"{yaml_path}: {error}") from error
        bundles[bundle.bundle_id] = bundle

    return bundles
