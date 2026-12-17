"""Selected-pack startup compilation and deeply immutable artifact delivery."""

from dataclasses import asdict, dataclass, field, replace
from hashlib import sha256
from pathlib import Path
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import Field, ValidationError

from companion_replay.compiler import compile_storyboard
from companion_replay.contract import load_contract
from companion_replay.evidence import canonical_json, load_catalog, validate_relative_path
from companion_replay.import_admission import validate_imported_recording_admission
from companion_replay.models import AuthoredModel, ClickThru, LocalKey, Title, WorkflowDefinition
from companion_replay.presentation import PresentationSource, compile_presentation
from companion_replay.uim_runtime.tape import (
    DEFAULT_EVENT_DELAY_MS,
    ReplayTape,
    compile_tape,
)
from companion_replay.validation import validate_recording


class ReplayConfigurationError(ValueError):
    """A safe, actionable startup error without raw invalid input values."""


class CustomerField(AuthoredModel):
    label: Title
    value: str = Field(min_length=1, max_length=1000)


class CustomerCard(AuthoredModel):
    fields: list[CustomerField] = Field(default_factory=list, max_length=30)
    activity: list[Annotated[str, Field(min_length=1, max_length=1000)]] = Field(
        default_factory=list, max_length=30
    )


class Welcome(AuthoredModel):
    title: Title
    description: str = Field(min_length=1, max_length=4000)


class AuthoredSource(AuthoredModel):
    kind: Literal["authored"]
    frames: str
    checklist: str | None = None
    story: str | None = None


class RecordingSource(AuthoredModel):
    kind: Literal["recording"]
    recording: str


class ReplayManifest(AuthoredModel):
    schema_version: Literal[1]
    replay_id: UUID | None = None
    presentation: str | None = None
    package_id: LocalKey
    display_name: Title
    description: str | None = Field(default=None, max_length=4000)
    initial_position: Literal[-1, 0] = 0
    disclaimer: str | None = Field(default=None, max_length=2000)
    customer_card: CustomerCard
    welcome: Welcome | None = None
    source: Annotated[AuthoredSource | RecordingSource, Field(discriminator="kind")]


@dataclass(frozen=True)
class ReplaySurface:
    """The replay page's mount-time composition (spec: uim-connector-transport).

    The same closed ``gecx:*`` registry the console's ``[surface]`` table
    drives; the replay service stamps its own served page so downstream
    consumers (the exec demo) inherit the primitive through vendor-sync. The
    defaults describe the playback surface: no composers mount, one viewer
    plays the recording, and no live transport choice exists.
    """

    composers: Literal["both", "agent-only", "none"] = "none"
    transport: Literal["chooser", "browser", "paired", "phone"] = "browser"
    seating: Literal["paired", "single-player"] = "single-player"
    companion_ui: Literal["uim", "react"] = "uim"


@dataclass(frozen=True)
class ReplayConfig:
    pack: Path | None = None
    contract_root: Path | None = None
    catalog: Path | None = None
    static_dir: Path | None = None
    library: Path | None = None
    surface: ReplaySurface = field(default_factory=ReplaySurface)


@dataclass(frozen=True)
class ReplayArtifact:
    artifact_id: str
    package_id: str
    recording_bytes: bytes
    package_bytes: bytes
    event_count: int
    checkpoint_count: int
    replay_id: str | None = None
    display_name: str = ""
    # The compiled notifier tape for authored packs; None for recordings.
    tape: ReplayTape | None = None


def safe_model_error(error: ValidationError, path: Path) -> ReplayConfigurationError:
    # Pydantic's human message can contain the rejected discriminator or a
    # validator's input even with include_input=False. Only emit locations and
    # stable diagnostic codes, never msg/context or the chained exception.
    details = "; ".join(
        f"{'.'.join(map(str, item['loc']))}: {item['type']}"
        for item in error.errors(include_input=False, include_context=False, include_url=False)[:8]
    )
    return ReplayConfigurationError(f"{path.name}: {details}")


def _pack_path(root: Path, relative: str) -> Path:
    try:
        validate_relative_path(relative)
    except ValueError:
        raise ReplayConfigurationError("pack source: unsafe relative path") from None
    path = (root / relative).resolve()
    if not path.is_relative_to(root.resolve()):
        raise ReplayConfigurationError("pack source: unsafe symlink outside selected pack")
    return path


def read_pack_file(root: Path, relative: str) -> bytes:
    path = _pack_path(root, relative)
    if not path.is_file():
        raise ReplayConfigurationError(f"{relative}: required pack file is missing")
    if path.stat().st_size > 8 * 1024 * 1024:
        raise ReplayConfigurationError(f"{relative}: pack input exceeds 8 MiB")
    return path.read_bytes()


def load_selected_pack(config: ReplayConfig) -> ReplayArtifact:
    """Compile once at startup; requests receive immutable bytes, never this loader."""
    if config.pack is None or config.library is not None:
        raise ReplayConfigurationError("select exactly one pack or library")
    root = config.pack.resolve()
    manifest_path = root / "manifest.json"
    try:
        manifest_bytes = read_pack_file(root, "manifest.json")
        manifest = ReplayManifest.model_validate_json(manifest_bytes)
    except ValidationError as error:
        raise safe_model_error(error, manifest_path) from None
    if manifest.presentation is not None and manifest.replay_id is None:
        raise ReplayConfigurationError("manifest.json: presentation requires a saved replayId UUID")
    contract = load_contract(source_root=config.contract_root)
    catalog_path = (
        config.catalog or Path(__file__).resolve().parent / "_library/recording-shapes/catalog.json"
    )
    try:
        catalog = load_catalog(catalog_path, contract=contract)
    except (ValueError, OSError) as error:
        if isinstance(error, ValidationError):
            raise safe_model_error(error, catalog_path) from None
        raise ReplayConfigurationError(f"catalog: {error}") from error
    identity_inputs = {
        "manifest": sha256(manifest_bytes).hexdigest(),
        "contract": contract.revision,
        "catalog": catalog.revision,
    }
    frames: ClickThru | None = None
    checklist: WorkflowDefinition | None = None
    try:
        if isinstance(manifest.source, AuthoredSource):
            # Validate the declared prose path without opening prose at runtime.
            if manifest.source.story is not None:
                _pack_path(root, manifest.source.story)
            frames_bytes = read_pack_file(root, manifest.source.frames)
            frames = ClickThru.model_validate_json(frames_bytes)
            identity_inputs["frames"] = sha256(frames_bytes).hexdigest()
            if manifest.source.checklist is not None:
                checklist_bytes = read_pack_file(root, manifest.source.checklist)
                checklist = WorkflowDefinition.model_validate_json(checklist_bytes)
                identity_inputs["checklist"] = sha256(checklist_bytes).hexdigest()
            compiled = compile_storyboard(
                frames,
                package_id=manifest.package_id,
                catalog=catalog,
                contract=contract,
                checklist=checklist,
            )
            recording_bytes = canonical_json(compiled.model_dump(mode="json", by_alias=True)).encode()
        else:
            recording_bytes = read_pack_file(root, manifest.source.recording)
        parsed = validate_recording(recording_bytes, contract=contract)
        recording: dict[str, Any] = parsed.model_dump(mode="json", by_alias=True)
        if recording["package"] != manifest.package_id:
            raise ValueError("recording.package does not match selected manifest packageId")
        if isinstance(manifest.source, RecordingSource):
            validate_imported_recording_admission(recording_bytes, catalog=catalog)
    except ValidationError as error:
        input_path = Path(
            manifest.source.frames
            if isinstance(manifest.source, AuthoredSource)
            else manifest.source.recording
        )
        raise safe_model_error(error, input_path) from None
    except (ValueError, OSError) as error:
        if isinstance(error, ReplayConfigurationError):
            raise
        raise ReplayConfigurationError(f"{manifest.package_id}: {error}") from error
    # Compiler upgrades may change output with identical authoring/DTO inputs.
    # Include the actual delivered bytes so ETags cannot hide that change.
    presentation = None
    event_delay_ms = DEFAULT_EVENT_DELAY_MS
    if manifest.presentation is not None:
        presentation_bytes = read_pack_file(root, manifest.presentation)
        try:
            authored_presentation = PresentationSource.model_validate_json(presentation_bytes)
            presentation = compile_presentation(authored_presentation, recording)
            event_delay_ms = authored_presentation.event_delay_ms
        except ValidationError as error:
            raise safe_model_error(error, Path(manifest.presentation)) from None
        except ValueError as error:
            raise ReplayConfigurationError(str(error)) from None
        identity_inputs["presentationSource"] = sha256(presentation_bytes).hexdigest()
        identity_inputs["presentation"] = sha256(canonical_json(presentation).encode()).hexdigest()
    tape = None
    if frames is not None:
        # The authored pack also compiles into notifier envelopes; the tape is
        # part of artifact identity so a compiler change refreshes ETags.
        tape = compile_tape(
            frames,
            package_id=manifest.package_id,
            catalog=catalog,
            checklist=checklist,
            event_delay_ms=event_delay_ms,
            beat_durations=(
                [beat["durationMs"] for beat in presentation["beats"]]
                if presentation is not None
                else None
            ),
        )
        identity_inputs["tape"] = sha256(canonical_json(asdict(tape)).encode()).hexdigest()
    identity_inputs["recording"] = sha256(recording_bytes).hexdigest()
    artifact_id = sha256(canonical_json(identity_inputs).encode()).hexdigest()
    descriptor = {
        "schemaVersion": 1,
        "packageId": manifest.package_id,
        "displayName": manifest.display_name,
        "initialPosition": manifest.initial_position,
        "disclaimer": manifest.disclaimer,
        "customerCard": manifest.customer_card.model_dump(mode="json"),
        "recordingUrl": "/api/replay/recording",
        "artifactId": artifact_id,
        "sourceKind": manifest.source.kind,
    }
    if manifest.replay_id is not None:
        descriptor["replayId"] = str(manifest.replay_id)
        descriptor["recordingUrl"] = f"/api/replay/demos/{manifest.replay_id}/recording"
    if presentation is not None:
        descriptor["presentation"] = presentation
    if manifest.description is not None:
        descriptor["description"] = manifest.description
    if manifest.welcome is not None:
        descriptor["welcome"] = manifest.welcome.model_dump(mode="json")
    return ReplayArtifact(
        artifact_id,
        manifest.package_id,
        recording_bytes,
        canonical_json(descriptor).encode(),
        len(recording["events"]),
        len(recording["checkpoints"]),
        str(manifest.replay_id) if manifest.replay_id is not None else None,
        manifest.display_name,
        tape,
    )


class LibraryManifest(AuthoredModel):
    schema_version: Literal[1]
    default_replay_id: UUID
    packs: list[str] = Field(min_length=1, max_length=100)


@dataclass(frozen=True)
class ReplayLibrary:
    artifacts: tuple[ReplayArtifact, ...]
    default: ReplayArtifact
    library_bytes: bytes
    library_id: str


def library_from_artifacts(artifacts: tuple[ReplayArtifact, ...], default: ReplayArtifact) -> ReplayLibrary:
    descriptor = {
        "schemaVersion": 1,
        "defaultReplayId": default.replay_id,
        "demos": [
            {
                "replayId": artifact.replay_id,
                "packageId": artifact.package_id,
                "displayName": artifact.display_name,
                "artifactId": artifact.artifact_id,
                "packageUrl": f"/api/replay/demos/{artifact.replay_id}/package"
                if artifact.replay_id
                else "/api/replay/package",
            }
            for artifact in artifacts
        ],
    }
    raw = canonical_json(descriptor).encode()
    return ReplayLibrary(artifacts, default, raw, sha256(raw).hexdigest())


def load_replay_library(config: ReplayConfig) -> ReplayLibrary:
    """Validate every explicit pack before exposing any immutable library."""
    if (config.pack is None) == (config.library is None):
        raise ReplayConfigurationError("select exactly one pack or library")
    if config.library is None:
        artifact = load_selected_pack(config)
        return library_from_artifacts((artifact,), artifact)
    path = config.library.resolve()
    try:
        manifest = LibraryManifest.model_validate_json(read_pack_file(path.parent, path.name))
    except ValidationError as error:
        raise safe_model_error(error, path) from None
    artifacts = tuple(
        load_selected_pack(replace(config, pack=_pack_path(path.parent, relative), library=None))
        for relative in manifest.packs
    )
    ids = [artifact.replay_id for artifact in artifacts]
    package_ids = [artifact.package_id for artifact in artifacts]
    if None in ids:
        raise ReplayConfigurationError("library: every pack requires a saved replayId UUID")
    if len(set(ids)) != len(ids) or len(set(package_ids)) != len(package_ids):
        raise ReplayConfigurationError("library: duplicate replayId or packageId")
    default = next(
        (artifact for artifact in artifacts if artifact.replay_id == str(manifest.default_replay_id)), None
    )
    if default is None:
        raise ReplayConfigurationError("library: defaultReplayId must select an included pack")
    return library_from_artifacts(artifacts, default)
