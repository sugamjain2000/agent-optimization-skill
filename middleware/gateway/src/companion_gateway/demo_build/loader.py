"""Validate front-end content and live tool fixtures in the current build.

Missing or invalid inputs name the exact file and field and refuse startup.
Tool data uses the existing MemberDirectory validator.
"""

from __future__ import annotations

import json
import os
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from pydantic.alias_generators import to_camel

from companion_gateway.companion_tools.models import MemberDirectory

# companion_gateway/demo_build/loader.py -> .../companion_gateway ->
# src -> gateway -> middleware -> repository root (one level deeper than
# companion_gateway/config.py's own ``_REPO_CONFIG`` resolution).
_REPO_ROOT = Path(__file__).resolve().parents[5]

_DEMO_ID_PATTERN = r"^[a-z][a-z0-9-]{1,63}$"
EXAMPLE_PROMPT_COUNT = 3
MAX_EXAMPLE_PROMPT_CHARS = 80


class DemoBuildError(RuntimeError):
    """A selected demo package failed validation.

    The message always names the offending file and field, e.g.
    ``"demo-build/demo-example/03-build/front-end/demo.toml: persona.member_id: ..."``.
    """


class _DemoSection(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class DemoPersona(_DemoSection):
    name: str = Field(min_length=1, max_length=120)
    member_id: str = Field(min_length=1, max_length=80)
    plan: str = Field(min_length=1, max_length=200)


class AssistViewSettings(_DemoSection):
    default: Literal["custom", "google-ui-modules"] = "custom"
    allow_switch: bool = Field(default=True, strict=True)


class DemoDefinition(_DemoSection):
    """Public demo identity and optional guided recording selection."""

    assist_view: AssistViewSettings = AssistViewSettings()
    id: str = Field(pattern=_DEMO_ID_PATTERN)
    display_name: str = Field(min_length=1, max_length=200)
    persona: DemoPersona
    golden: str | None = Field(default=None, pattern=r"^[a-zA-Z0-9_-]+\.json$", max_length=200)


class _CamelSection(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        extra="forbid",
        frozen=True,
    )


class DemoBrand(_CamelSection):
    """``brand.json`` — names, colours, copy."""

    display_name: str = Field(min_length=1, max_length=200)
    short_name: str = Field(min_length=1, max_length=80)
    disclaimer: str = Field(min_length=1, max_length=500)


class DemoCustomerCardField(_DemoSection):
    label: str = Field(min_length=1, max_length=80)
    value: str = Field(min_length=1, max_length=200)


class DemoCustomerCard(_DemoSection):
    """``fixtures/crm.json`` — the customer card the cockpit shows."""

    fields: list[DemoCustomerCardField] = Field(min_length=1, max_length=20)
    activity: list[str] = Field(default_factory=list, max_length=20)


class DemoCallerScenario(_DemoSection):
    id: str = Field(min_length=1, max_length=80)
    title: str = Field(min_length=1, max_length=120)
    opening: str = Field(min_length=1, max_length=400)
    details: list[str] = Field(min_length=1, max_length=10)


class DemoCallerCharacter(_DemoSection):
    id: str = Field(min_length=1, max_length=80)
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(min_length=1, max_length=200)
    scenarios: list[DemoCallerScenario] = Field(min_length=1, max_length=20)


class DemoCallerBriefs(_DemoSection):
    """``callers.json`` — the caller seat's private briefs.

    Characters and scenarios only: no room, profile, or provider binding
    (`frontend/src/hosts/paired/CallerCharacterPicker.tsx` renders this
    read-only).
    """

    characters: list[DemoCallerCharacter] = Field(min_length=1, max_length=20)


@dataclass(frozen=True, slots=True)
class LoadedDemoBuild:
    """The fully validated package, ready to compose into the runtime."""

    id: str
    root: Path
    manifest: DemoDefinition
    brand: DemoBrand
    customer_card: DemoCustomerCard
    example_prompts: tuple[str, str, str]
    caller_briefs: DemoCallerBriefs
    directory: MemberDirectory
    directory_path: Path


def build_root() -> Path:
    """Current build, with an explicit directory override for example rehearsal."""
    selected = Path(os.environ.get("CONSOLE_BUILD_DIR", "demo-build/03-build"))
    return (selected if selected.is_absolute() else _REPO_ROOT / selected).resolve()


def cue_bundles_path(*, root: Path | None = None, library: str | None = None) -> Path:
    """The build's cue-bundle fixture directory (``live-companion/<library>/``)."""
    return (root or build_root()) / "live-companion" / (library or "cue-bundles")


def member_directory_path(*, root: Path | None = None) -> Path:
    return (root or build_root()) / "live-companion/configure/tools-app/fixtures/members.json"


def caller_briefs_path(*, root: Path | None = None) -> Path:
    return (root or build_root()) / "front-end/callers.json"


def current_member_directory_path() -> Path:
    return member_directory_path()


def _read_json(path: Path) -> object:
    if not path.is_file():
        raise DemoBuildError(f"{path}: file is missing")
    try:
        with path.open(encoding="utf-8") as handle:
            return json.load(handle)
    except json.JSONDecodeError as error:
        raise DemoBuildError(f"{path}: invalid JSON: {error}") from error


def _error_location(error: ValidationError) -> str:
    first = error.errors()[0]
    location = ".".join(str(part) for part in first["loc"])
    return location or "<root>"


def _validate_json[ModelT: BaseModel](path: Path, model: type[ModelT]) -> ModelT:
    data = _read_json(path)
    try:
        return model.model_validate(data)
    except ValidationError as error:
        raise DemoBuildError(f"{path}: {_error_location(error)}: {error.errors()[0]['msg']}") from error


def _validate_example_prompts(path: Path) -> tuple[str, str, str]:
    raw = _read_json(path)
    if not isinstance(raw, list) or len(raw) != EXAMPLE_PROMPT_COUNT:
        raise DemoBuildError(
            f"{path}: <root>: must be a JSON array of exactly {EXAMPLE_PROMPT_COUNT} strings"
        )
    for index, item in enumerate(raw):
        if not isinstance(item, str) or not (1 <= len(item) <= MAX_EXAMPLE_PROMPT_CHARS):
            raise DemoBuildError(
                f"{path}: [{index}]: must be a string of 1-{MAX_EXAMPLE_PROMPT_CHARS} characters"
            )
    return (raw[0], raw[1], raw[2])


def load_demo_build(*, root: Path | None = None) -> LoadedDemoBuild:
    """Validate the current build's front-end content and live tool fixtures."""
    resolved_root = root or build_root()
    package_dir = resolved_root / "front-end"
    if not package_dir.is_dir():
        raise DemoBuildError(f"{package_dir}: build folder is missing")

    manifest_path = package_dir / "demo.toml"
    if not manifest_path.is_file():
        raise DemoBuildError(f"{manifest_path}: file is missing")
    try:
        with manifest_path.open("rb") as handle:
            raw_manifest = tomllib.load(handle)
    except tomllib.TOMLDecodeError as error:
        raise DemoBuildError(f"{manifest_path}: invalid TOML: {error}") from error
    try:
        manifest = DemoDefinition.model_validate(raw_manifest)
    except ValidationError as error:
        raise DemoBuildError(
            f"{manifest_path}: {_error_location(error)}: {error.errors()[0]['msg']}"
        ) from error
    if manifest.golden is not None:
        recording = resolved_root / "companion-replay/recordings" / manifest.golden
        if not recording.is_file():
            raise DemoBuildError(f"{recording}: selected recording is missing")

    brand = _validate_json(package_dir / "brand.json", DemoBrand)
    customer_card = _validate_json(package_dir / "customer-card.json", DemoCustomerCard)
    example_prompts = _validate_example_prompts(package_dir / "example-prompts.json")
    caller_briefs = _validate_json(caller_briefs_path(root=resolved_root), DemoCallerBriefs)
    directory_path = member_directory_path(root=resolved_root)
    directory = _validate_json(directory_path, MemberDirectory)

    return LoadedDemoBuild(
        id=manifest.id,
        root=resolved_root,
        manifest=manifest,
        brand=brand,
        customer_card=customer_card,
        example_prompts=example_prompts,
        caller_briefs=caller_briefs,
        directory=directory,
        directory_path=directory_path,
    )
