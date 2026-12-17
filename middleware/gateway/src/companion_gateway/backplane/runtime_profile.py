"""Server-persisted Backplane runtime profile and the 6 canonical modality presets."""

from __future__ import annotations

import os
from collections.abc import Mapping
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from companion_gateway.access.tenant import is_tenant_mode
from companion_gateway.backplane.assist_facts import validate_same_project_pair
from companion_gateway.backplane.assist_lookups import (
    normalize_companion_agent,
    normalize_conversation_profile,
)
from companion_gateway.backplane.readiness_models import JourneyType
from companion_gateway.config import SurfaceConfig
from companion_gateway.runtime.documents import (
    DocumentBackend,
    DocumentTransaction,
    InMemoryDocumentBackend,
)

PresetId = Literal[
    "replay_showcase",
    "solo_chat_live",
    "solo_voice_dual_mic",
    "paired_co_sell",
    "customer_tenant_pilot",
    "twilio_phone_desk",
    "custom",
]

BrandId = Literal["default", "cymbal-bank", "cymbal-mobile", "cymbal-direct"]
SeatingMode = Literal["single-player", "paired", "telephony"]
TransportMode = Literal["browser", "paired", "phone", "chooser"]
ComposersMode = Literal["both", "agent-only", "none"]
CompanionUiMode = Literal["uim", "react"]
AssistSourceMode = Literal["live", "cues", "synthetic", "replay"]
AuthMode = Literal["open", "invite_rbac"]

RUNTIME_PROFILE_DOC_PATH = "runtime_profile/active"


class ModalityPreset(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: PresetId
    label: str
    summary: str
    journey: JourneyType
    seating: SeatingMode
    transport: TransportMode
    composers: ComposersMode
    companion_ui: CompanionUiMode
    assist_source: AssistSourceMode
    auth_mode: AuthMode
    warm_handoff_enabled: bool = False
    qa_judge_enabled: bool = True


MODALITY_PRESETS: tuple[ModalityPreset, ...] = (
    ModalityPreset(
        id="replay_showcase",
        label="1. Zero-Risk Pitch (Replay / Guided)",
        summary="Deterministic replay tapes and guided walkthroughs with zero cloud credentials required.",
        journey="replay_cockpit",
        seating="single-player",
        transport="browser",
        composers="agent-only",
        companion_ui="uim",
        assist_source="replay",
        auth_mode="open",
        warm_handoff_enabled=False,
        qa_judge_enabled=False,
    ),
    ModalityPreset(
        id="solo_chat_live",
        label="2. Solo Presenter — 2-Way Chat",
        summary="One presenter types both Caller and Agent turns in a single browser window.",
        journey="desktop_text",
        seating="single-player",
        transport="browser",
        composers="both",
        companion_ui="uim",
        assist_source="live",
        auth_mode="open",
        warm_handoff_enabled=False,
        qa_judge_enabled=True,
    ),
    ModalityPreset(
        id="solo_voice_dual_mic",
        label="3. Solo Presenter — 2-Mic Voice (Caller | Muted | Agent)",
        summary="One presenter speaks both sides using the 3-position Caller | Muted | Agent microphone crossfader.",
        journey="desktop_voice",
        seating="single-player",
        transport="browser",
        composers="none",
        companion_ui="uim",
        assist_source="live",
        auth_mode="open",
        warm_handoff_enabled=False,
        qa_judge_enabled=True,
    ),
    ModalityPreset(
        id="paired_co_sell",
        label="4. 2-Browser Live Role-Play (Co-Sell / Internal)",
        summary="Two browsers join Caller and Agent seats via the waiting room with character briefs.",
        journey="paired_text",
        seating="paired",
        transport="chooser",
        composers="agent-only",
        companion_ui="uim",
        assist_source="live",
        auth_mode="open",
        warm_handoff_enabled=False,
        qa_judge_enabled=True,
    ),
    ModalityPreset(
        id="customer_tenant_pilot",
        label="5. Customer Tenant Leave-Behind (Invite-RBAC)",
        summary="7-day personal HMAC invite links (/invite/<token>), caller < agent < admin RBAC, and Post-Call Gemini QA Judge.",
        journey="paired_text",
        seating="paired",
        transport="chooser",
        composers="agent-only",
        companion_ui="uim",
        assist_source="live",
        auth_mode="invite_rbac",
        warm_handoff_enabled=True,
        qa_judge_enabled=True,
    ),
    ModalityPreset(
        id="twilio_phone_desk",
        label="6. Twilio Phone-In Desk (Direct or VA Warm Handoff)",
        summary="Real PSTN caller dials a Twilio number into the Agent desktop with optional CES VA warm handoff.",
        journey="phone_direct_agent",
        seating="telephony",
        transport="phone",
        composers="none",
        companion_ui="uim",
        assist_source="live",
        auth_mode="open",
        warm_handoff_enabled=True,
        qa_judge_enabled=True,
    ),
)

PRESETS_BY_ID: dict[PresetId, ModalityPreset] = {p.id: p for p in MODALITY_PRESETS}


class RuntimeProfileRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: int = Field(default=1, ge=1)
    preset_id: PresetId = "paired_co_sell"
    active_brand: BrandId = "default"
    seating: SeatingMode = "paired"
    transport: TransportMode = "chooser"
    composers: ComposersMode = "both"
    companion_ui: CompanionUiMode = "uim"
    assist_source: AssistSourceMode = "live"
    auth_mode: AuthMode = "open"
    warm_handoff_enabled: bool = False
    qa_judge_enabled: bool = True
    live_translation: bool = False
    customer_language: str = "es-US"
    companion_agent_name: str = ""
    conversation_profile: str = ""

    def to_surface_config(self) -> SurfaceConfig:
        """Convert to SurfaceConfig for dynamic HTML <meta name="gecx:*"> stamping."""
        surface_seating: Literal["paired", "single-player"] = (
            "paired" if self.seating == "paired" else "single-player"
        )
        surface_transport: Literal["chooser", "browser", "paired", "phone"] = (
            "phone" if self.seating == "telephony" and self.transport == "chooser" else self.transport
        )
        return SurfaceConfig(
            seating=surface_seating,
            transport=surface_transport,
            composers=self.composers,
        )


class RuntimeProfileUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_version: int = Field(default=1, ge=1)
    preset_id: PresetId | None = None
    active_brand: BrandId | None = None
    seating: SeatingMode | None = None
    transport: TransportMode | None = None
    composers: ComposersMode | None = None
    companion_ui: CompanionUiMode | None = None
    assist_source: AssistSourceMode | None = None
    auth_mode: AuthMode | None = None
    warm_handoff_enabled: bool | None = None
    qa_judge_enabled: bool | None = None
    live_translation: bool | None = None
    customer_language: str | None = None
    companion_agent_name: str | None = None
    conversation_profile: str | None = None


class StaleRuntimeProfileError(RuntimeError):
    """Raised when expected_version does not match the stored RuntimeProfileRecord version."""

    def __init__(self, current_version: int) -> None:
        self.current_version = current_version
        super().__init__(
            f"Runtime profile version conflict (current version is {current_version})."
        )


class TenantAuthModeLockError(RuntimeError):
    """Raised when attempting to downgrade auth_mode to 'open' while AA_DEMO_TENANT is locked."""

    def __init__(self) -> None:
        super().__init__(
            "Cannot downgrade auth_mode to 'open' when AA_DEMO_TENANT environment lock is active."
        )


def _infer_preset_id(
    seating: SeatingMode,
    transport: TransportMode,
    composers: ComposersMode,
    assist_source: AssistSourceMode,
    auth_mode: AuthMode,
) -> PresetId:
    for preset in MODALITY_PRESETS:
        if (
            preset.seating == seating
            and preset.transport == transport
            and preset.composers == composers
            and preset.assist_source == assist_source
            and preset.auth_mode == auth_mode
        ):
            return preset.id
    if seating == "paired" and auth_mode == "invite_rbac":
        return "customer_tenant_pilot"
    if seating == "paired":
        return "paired_co_sell"
    if seating == "telephony" or transport == "phone":
        return "twilio_phone_desk"
    if assist_source == "replay":
        return "replay_showcase"
    if composers == "none":
        return "solo_voice_dual_mic"
    if seating == "single-player":
        return "solo_chat_live"
    return "custom"


class RuntimeProfileStore:
    """Persists the active RuntimeProfileRecord in DocumentBackend with optimistic locking."""

    def __init__(
        self,
        backend: DocumentBackend | None = None,
        *,
        default_surface: SurfaceConfig | None = None,
        default_companion_ui: CompanionUiMode = "uim",
        default_brand: BrandId = "default",
        default_conversation_profile: str = "",
        default_companion_agent_name: str = "",
        env: Mapping[str, str] | None = None,
    ) -> None:
        self.backend: DocumentBackend = backend or InMemoryDocumentBackend()
        self._default_surface = default_surface or SurfaceConfig()
        self._default_companion_ui: CompanionUiMode = default_companion_ui
        self._default_brand: BrandId = default_brand
        self._default_conversation_profile = normalize_conversation_profile(default_conversation_profile)
        self._default_companion_agent_name = normalize_companion_agent(default_companion_agent_name)
        self._env = env

    def _effective_env(self) -> Mapping[str, str]:
        return self._env if self._env is not None else os.environ

    @property
    def tenant_locked(self) -> bool:
        return is_tenant_mode(self._effective_env())

    def _default_record(self) -> RuntimeProfileRecord:
        auth_mode: AuthMode = "invite_rbac" if self.tenant_locked else "open"
        seating: SeatingMode = self._default_surface.seating
        transport: TransportMode = self._default_surface.transport
        composers: ComposersMode = self._default_surface.composers
        preset_id = _infer_preset_id(seating, transport, composers, "live", auth_mode)
        return RuntimeProfileRecord(
            version=1,
            preset_id=preset_id,
            active_brand=self._default_brand,
            seating=seating,
            transport=transport,
            composers=composers,
            companion_ui=self._default_companion_ui,
            assist_source="live",
            auth_mode=auth_mode,
            warm_handoff_enabled=auth_mode == "invite_rbac",
            qa_judge_enabled=True,
            live_translation=False,
            customer_language="es-US",
            companion_agent_name=self._default_companion_agent_name,
            conversation_profile=self._default_conversation_profile,
        )

    def get_active(self) -> RuntimeProfileRecord:
        raw = self.backend.get(RUNTIME_PROFILE_DOC_PATH)
        if raw is None:
            record = self._default_record()
        else:
            try:
                record = RuntimeProfileRecord.model_validate(raw)
            except Exception:
                record = self._default_record()
        if self.tenant_locked and record.auth_mode != "invite_rbac":
            record = record.model_copy(update={"auth_mode": "invite_rbac"})
        return record

    def update(self, req: RuntimeProfileUpdateRequest) -> RuntimeProfileRecord:
        if self.tenant_locked and req.auth_mode == "open":
            raise TenantAuthModeLockError()

        normalized_comp = (
            normalize_companion_agent(req.companion_agent_name)
            if req.companion_agent_name is not None
            else None
        )
        normalized_prof = (
            normalize_conversation_profile(req.conversation_profile)
            if req.conversation_profile is not None
            else None
        )
        if normalized_comp is not None or normalized_prof is not None:
            validate_same_project_pair(
                companion_agent_name=normalized_comp or "",
                conversation_profile=normalized_prof or "",
                env=self._effective_env(),
            )

        def _tx(tx: DocumentTransaction) -> RuntimeProfileRecord:
            raw = tx.get(RUNTIME_PROFILE_DOC_PATH)
            if raw is None:
                current = self._default_record()
            else:
                try:
                    current = RuntimeProfileRecord.model_validate(raw)
                except Exception:
                    current = self._default_record()
            if self.tenant_locked and current.auth_mode != "invite_rbac":
                current = current.model_copy(update={"auth_mode": "invite_rbac"})

            if req.expected_version != current.version:
                raise StaleRuntimeProfileError(current.version)

            next_data = current.model_dump()
            if req.preset_id is not None and req.preset_id in PRESETS_BY_ID:
                preset = PRESETS_BY_ID[req.preset_id]
                next_data.update(
                    {
                        "preset_id": preset.id,
                        "seating": preset.seating,
                        "transport": preset.transport,
                        "composers": preset.composers,
                        "companion_ui": preset.companion_ui,
                        "assist_source": preset.assist_source,
                        "auth_mode": "invite_rbac" if self.tenant_locked else preset.auth_mode,
                        "warm_handoff_enabled": preset.warm_handoff_enabled,
                        "qa_judge_enabled": preset.qa_judge_enabled,
                    }
                )
            elif req.preset_id == "custom":
                next_data["preset_id"] = "custom"

            for field_name in (
                "active_brand",
                "seating",
                "transport",
                "composers",
                "companion_ui",
                "assist_source",
                "auth_mode",
                "warm_handoff_enabled",
                "qa_judge_enabled",
                "live_translation",
                "customer_language",
            ):
                val = getattr(req, field_name)
                if val is not None:
                    next_data[field_name] = val

            if normalized_comp is not None:
                next_data["companion_agent_name"] = normalized_comp
            if normalized_prof is not None:
                next_data["conversation_profile"] = normalized_prof

            validate_same_project_pair(
                companion_agent_name=str(next_data.get("companion_agent_name") or ""),
                conversation_profile=str(next_data.get("conversation_profile") or ""),
                env=self._effective_env(),
            )

            if self.tenant_locked:
                next_data["auth_mode"] = "invite_rbac"

            if req.preset_id is None:
                next_data["preset_id"] = _infer_preset_id(
                    next_data["seating"],
                    next_data["transport"],
                    next_data["composers"],
                    next_data["assist_source"],
                    next_data["auth_mode"],
                )

            next_data["version"] = current.version + 1
            updated = RuntimeProfileRecord.model_validate(next_data)
            tx.set(RUNTIME_PROFILE_DOC_PATH, updated.model_dump(mode="json"))
            return updated

        return self.backend.run_transaction(_tx)
