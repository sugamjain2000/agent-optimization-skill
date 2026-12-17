"""Typed checked-in configuration.

Stable behavior lives in `console.config.toml` at the repository root.
Secrets, credentials, and machine or deployment overrides stay outside Git;
the only supported override is `CONSOLE_CONFIG`, which points the process at
an alternate TOML file (used by tests and deployments).
"""

from __future__ import annotations

import os
import re
import tomllib
from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

_REPO_CONFIG = Path(__file__).resolve().parents[4] / "console.config.toml"


class _Section(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ProviderConfig(_Section):
    """Agent Assist resource placeholders; empty until a demo profile is selected."""

    project: str = ""
    location: str = "us"
    conversation_profile_id: str = ""
    bidi_streaming_assist: bool = True
    # Each action declares only fields its tool actually consumes and may expose
    # for human review. Undeclared actions have no editable parameters.
    reviewable_tool_parameters: dict[str, tuple[str, ...]] = Field(default_factory=dict, max_length=32)
    # Known outcomes per tool action that permit attaching completion receipts.
    known_tool_outcomes: dict[str, tuple[str, ...]] = Field(default_factory=dict, max_length=32)

    @field_validator("reviewable_tool_parameters", "known_tool_outcomes")
    @classmethod
    def validate_action_string_tuples(cls, value: dict[str, tuple[str, ...]]) -> dict[str, tuple[str, ...]]:
        identifier = re.compile(r"^[a-z][a-z0-9_]{0,79}$")
        for action, keys in value.items():
            if identifier.fullmatch(action) is None or len(keys) > 10 or len(set(keys)) != len(keys):
                raise ValueError("invalid action or string tuple in configuration")
            if any(identifier.fullmatch(key) is None for key in keys):
                raise ValueError("invalid identifier in configuration list")
        return value

    @property
    def configured(self) -> bool:
        return bool(self.project and self.location and self.conversation_profile_id)


_PULL_SUBSCRIPTION_ENTRY = re.compile(
    r"^(?P<kind>conversation|suggestion):"
    r"projects/(?P<project>[a-z][a-z0-9-]{4,28}[a-z0-9])/"
    r"subscriptions/(?P<name>[A-Za-z][A-Za-z0-9_.~+%-]{2,254})$"
)


class ProviderPullConfig(_Section):
    """Pull subscriptions read through the same handler push events use.

    Each entry is ``"<kind>:<subscription>"`` where kind names the topic the
    subscription drains — ``suggestion`` for the profile's suggestions topic,
    ``conversation`` for its lifecycle topic — because a pull response carries
    no URL path to tell the ingress apart the way the push routes do. Real
    subscription names stay out of this checked-in file (REQ-H1); set
    `CONSOLE_PROVIDER_PULL_SUBSCRIPTIONS` instead. Empty means off.
    """

    subscriptions: tuple[str, ...] = ()

    @field_validator("subscriptions")
    @classmethod
    def validate_subscriptions(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(value) > 8:
            raise ValueError("too many pull subscriptions")
        seen: set[str] = set()
        for entry in value:
            match = _PULL_SUBSCRIPTION_ENTRY.fullmatch(entry)
            if match is None:
                raise ValueError(f"malformed pull subscription entry: {entry!r}")
            if entry in seen:
                raise ValueError(f"duplicate pull subscription entry: {entry!r}")
            seen.add(entry)
        return value


class FeatureConfig(_Section):
    text: bool = True
    voice: bool = False


class SurfaceConfig(_Section):
    """Mount-time surface composition (spec: uim-connector-transport).

    Stamped into every served page as ``gecx:*`` meta tags so hosts can read
    the deployment's composition synchronously before hydration:

    - ``composers`` selects which text composers the presenter surface mounts
      (``both`` = one browser plays both roles, ``agent-only`` = agent input
      only, ``none`` = an audio-only surface mounts no composers).
    - ``transport`` pins the audio path for voice calls or ``chooser`` exposes
      the operator control (browser microphone / paired browser / phone).
    - ``seating`` decides whether the caller may seat in a second paired
      browser (``paired``) or one presenter plays both roles
      (``single-player``).

    The registry is closed: new flags are schema fields here, one stamped
    meta, and a spec row — never free strings.
    """

    composers: Literal["both", "agent-only", "none"] = "both"
    transport: Literal["chooser", "browser", "paired", "phone"] = "browser"
    seating: Literal["paired", "single-player"] = "paired"


class ReplayHostConfig(_Section):
    """Explicitly compose the separate Replay service in the console host."""

    enabled: bool = False
    library: str | None = Field(
        default=None, min_length=1, max_length=64, pattern=r"^[a-z][a-z0-9-]{0,58}\.json$"
    )
    selected: str = Field(default="replay-01", min_length=1, max_length=64, pattern=r"^[a-z][a-z0-9-]{0,63}$")


class CuesConfig(_Section):
    """Cue bundle fixtures: deterministic storyboards for the live leg.

    ``library`` names a directory of ``*.yaml`` cue bundles inside the current
    build (``<build>/live-companion/<library>/``), loaded at startup the way
    ``[replay] library`` loads its packs. Unset falls back to the bundles
    shipped inside the gateway package. ``default_bundle`` picks the active
    bundle at boot; the watermark can still switch bundles at runtime.
    """

    library: str | None = Field(
        default=None, min_length=1, max_length=64, pattern=r"^[a-z][a-z0-9-]{0,63}$"
    )
    default_bundle: str | None = Field(
        default=None, min_length=1, max_length=128, pattern=r"^[a-z][a-z0-9-]{0,127}$"
    )


class LimitConfig(_Section):
    max_turn_chars: int = Field(default=2000, ge=1, le=4_000)
    max_call_seconds: int = Field(default=1800, ge=60, le=14_400)
    offer_lifetime_seconds: int = Field(default=60, ge=5, le=120)
    max_pending_media_handshakes: int = Field(default=16, ge=1, le=256)
    new_sessions_per_ten_minutes: int = Field(default=20, ge=1, le=20)
    new_sessions_burst_per_minute: int = Field(default=12, ge=1, le=12)
    lifecycle_per_minute: int = Field(default=12, ge=1, le=12)
    messages_per_minute: int = Field(default=60, ge=1, le=60)
    messages_burst_per_ten_seconds: int = Field(default=10, ge=1, le=10)
    companion_per_minute: int = Field(default=12, ge=1, le=12)
    feedback_per_minute: int = Field(default=10, ge=1, le=10)


class ServerConfig(_Section):
    allowed_origin: str = "http://127.0.0.1:5173"
    static_root: Path | None = None
    static_entrypoint: Literal["index.html", "demo.html", "replay.html"] = "index.html"

    @field_validator("allowed_origin")
    @classmethod
    def validate_allowed_origin(cls, value: str) -> str:
        parsed = urlsplit(value)
        if (
            parsed.scheme not in {"http", "https"}
            or parsed.hostname is None
            or parsed.username is not None
            or parsed.password is not None
            or parsed.path
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError("allowed origin must be one exact HTTP(S) origin")
        try:
            _ = parsed.port
        except ValueError:
            raise ValueError("allowed origin must contain a valid port") from None
        return value


class PairedRuntimeConfig(_Section):
    """Stable, non-secret binding for the optional two-browser runtime."""

    enabled: bool = False
    tenant_slug: str = Field(default="demo-tenant", min_length=2, max_length=64)
    room_slug: str = Field(default="demo-room", min_length=3, max_length=64)
    runtime_revision: int = Field(default=1, ge=1)
    room_generation: int = Field(default=1, ge=1)
    cookie_mode: Literal["loopback", "hosted"] = "loopback"


class PresenterRuntimeConfig(_Section):
    """Explicit registration gate for the protected standalone presenter host."""

    enabled: bool = False
    # Admit every presenter request without a deployment check, so a local
    # gateway can drive live Agent Assist from this machine's browser.
    # ConsoleConfig refuses it unless the allowed origin is loopback.
    local_admission: bool = False


class CompanionToolsConfig(_Section):
    """Explicit route switch; audience and principal are injected at runtime.

    The OIDC audience (REQ-H1) is effectively this deployment's own reachable
    base URL (or the tunnel hostname CES was pointed at), which differs per
    environment and must never live in this checked-in file. Set
    `CONSOLE_COMPANION_TOOLS_AUDIENCE` and
    `CONSOLE_COMPANION_TOOLS_SERVICE_ACCOUNT_EMAIL` instead.
    """

    enabled: bool = False


class UimConfig(_Section):
    """Explicit opt-in for the Google UI Modules connector substrate.

    Mounts the Socket.IO notifier, the session-bound token route, and the
    allow-listed Dialogflow proxy under ``/api/v1/uim`` (spec:
    uim-connector-transport). Requires the paired runtime, paired text, and a
    configured provider; the join-token secret is derived from the session
    signing key, never stored here.
    """

    enabled: bool = False


class TelephonyConfig(_Section):
    """Explicit opt-in for the Twilio phone-in leg (spec: uim-connector-transport).

    The checked-in file carries only the switch. Account SID, auth token, API
    key pair, number and public origin arrive through ``CONSOLE_TWILIO_*``
    environment variables — secrets never live in this file or in Git.
    Requires the presenter runtime; the phone leg binds to a presenter's armed
    ``twilio_phone`` call and routes through that call's participant stream.
    """

    enabled: bool = False


class StorageConfig(_Section):
    """Event persistence selection without credentials or secret material."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    mode: Literal["memory", "firestore", "sqlite"] = "memory"
    namespace: str = Field(default="demo-console", min_length=1, max_length=64)
    firestore_project: str = Field(default="", max_length=30)
    firestore_database: str = Field(default="(default)", min_length=1, max_length=63)
    sqlite_path: str = Field(default=".data/gateway.sqlite3", min_length=1, max_length=256)

    @field_validator("namespace")
    @classmethod
    def validate_namespace(cls, value: str) -> str:
        if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", value) is None:
            raise ValueError("namespace must be one safe path segment")
        return value

    @field_validator("firestore_project")
    @classmethod
    def validate_firestore_project(cls, value: str) -> str:
        if value and re.fullmatch(r"[a-z][a-z0-9-]{4,28}[a-z0-9]", value) is None:
            raise ValueError("firestore project must be empty or a valid project id")
        return value

    @field_validator("firestore_database")
    @classmethod
    def validate_firestore_database(cls, value: str) -> str:
        if value != "(default)" and re.fullmatch(r"[a-z][a-z0-9-]{2,61}[a-z0-9]", value) is None:
            raise ValueError("firestore database must be '(default)' or a safe database id")
        return value

    @model_validator(mode="after")
    def validate_mode_fields(self) -> StorageConfig:
        if self.mode == "memory":
            if self.firestore_project:
                raise ValueError("memory storage cannot select a Firestore project")
            if self.firestore_database != "(default)":
                raise ValueError("memory storage cannot select a Firestore database")
        elif self.mode == "sqlite":
            if self.firestore_project:
                raise ValueError("sqlite storage cannot select a Firestore project")
            if self.firestore_database != "(default)":
                raise ValueError("sqlite storage cannot select a Firestore database")
        elif not self.firestore_project:
            raise ValueError("firestore storage requires an explicit project id")
        return self


class ConsoleConfig(_Section):
    provider: ProviderConfig = ProviderConfig()
    replay: ReplayHostConfig = ReplayHostConfig()
    cues: CuesConfig = CuesConfig()
    features: FeatureConfig = FeatureConfig()
    surface: SurfaceConfig = SurfaceConfig()
    limits: LimitConfig = LimitConfig()
    server: ServerConfig = ServerConfig()
    storage: StorageConfig = StorageConfig()
    paired: PairedRuntimeConfig = PairedRuntimeConfig()
    presenter: PresenterRuntimeConfig = PresenterRuntimeConfig()
    provider_pull: ProviderPullConfig = ProviderPullConfig()
    companion_tools: CompanionToolsConfig = CompanionToolsConfig()
    uim: UimConfig = UimConfig()
    telephony: TelephonyConfig = TelephonyConfig()

    @model_validator(mode="after")
    def validate_local_presenter_admission(self) -> ConsoleConfig:
        if self.presenter.local_admission:
            if not self.presenter.enabled:
                raise ValueError("presenter local admission requires the presenter runtime")
            if urlsplit(self.server.allowed_origin).hostname not in {"127.0.0.1", "localhost"}:
                raise ValueError("presenter local admission requires a loopback allowed origin")
        return self


def load_config(path: Path | None = None) -> ConsoleConfig:
    resolved = path or Path(os.environ.get("CONSOLE_CONFIG", _REPO_CONFIG))
    with resolved.open("rb") as handle:
        return ConsoleConfig.model_validate(tomllib.load(handle))


@lru_cache(maxsize=1)
def get_config() -> ConsoleConfig:
    return load_config()
