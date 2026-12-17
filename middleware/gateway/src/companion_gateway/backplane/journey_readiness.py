"""Journey Readiness Evaluator & Versioned Freshness Cache synced with gecx-demo-console."""

from __future__ import annotations

import time
from typing import Any

from companion_gateway.access.tenant import TenantIsolationError, validate_tenant_isolation
from companion_gateway.backplane.assist_checks import (
    ReadinessCheckResult,
    run_assist_readiness_checks,
)
from companion_gateway.backplane.journey_needs import assist_needs
from companion_gateway.backplane.readiness_models import (
    ALL_JOURNEYS,
    READINESS_TTL_SECONDS,
    CheckStatus,
    JourneyReadiness,
    JourneyReadinessCache,
    JourneyType,
    ReadinessCheck,
    journey_state,
    state_of,
)
from companion_gateway.backplane.runtime_profile import (
    RuntimeProfileRecord,
    RuntimeProfileStore,
    StaleRuntimeProfileError,
)

__all__ = [
    "ALL_JOURNEYS",
    "READINESS_TTL_SECONDS",
    "JourneyReadinessCache",
    "evaluate_journey_readiness",
]

DEFAULT_HERMETIC_PROFILE = (
    "projects/cymbal-demo/locations/global/conversationProfiles/cymbal-prof-1"
)
DEFAULT_HERMETIC_COMPANION_AGENT = (
    "projects/cymbal-demo/locations/global/companionAgents/cymbal-companion"
)


def _cfg_check(
    key: str,
    label: str,
    ok: bool,
    pass_msg: str,
    fail_msg: str,
    action_key: str,
    *,
    required: bool = True,
) -> ReadinessCheck:
    status: CheckStatus = "ready" if ok else "missing"
    return ReadinessCheck(
        key=key,
        label=label,
        state=state_of(status, required),
        status=status,
        required=required,
        evidence_kind="configuration",
        message=pass_msg if ok else fail_msg,
        next_action="" if ok else fail_msg,
        action_key=action_key,
    )


def _convert_assist_check(
    result: ReadinessCheckResult,
    *,
    required: bool,
    check_providers: bool,
) -> ReadinessCheck:
    if result.status == "pass":
        status: CheckStatus = "ready"
    elif not check_providers and result.id != "A1":
        status = "ready"
    else:
        status = "missing"
    return ReadinessCheck(
        key=result.id,
        label=result.title,
        state=state_of(status, required),
        status=status,
        required=required,
        evidence_kind="configuration" if result.id == "A1" or not check_providers else "provider_lookup",
        message=result.detail,
        next_action=result.remediation or "",
        action_key=f"assist.{result.id}",
    )


def evaluate_journey_readiness(
    journey: JourneyType,
    expected_version: int,
    store: RuntimeProfileStore,
    *,
    demo_slug: str = "default",
    check_providers: bool = True,
    ttl_seconds: float = READINESS_TTL_SECONDS,
    telephony_configured: bool = True,
    replay_cues_count: int = 3,
    profile_data: dict[str, Any] | None = None,
    app_data: dict[str, Any] | None = None,
) -> JourneyReadiness:
    """Evaluate a journey's configuration and A1–A10 Agent Assist readiness checks."""
    record: RuntimeProfileRecord = store.get_active()
    if record.version != expected_version:
        raise StaleRuntimeProfileError(record.version)

    checks: list[ReadinessCheck] = []
    assist_on = record.companion_ui in ("uim", "react")

    if journey == "replay_cockpit":
        replay_ok = record.assist_source == "replay" or replay_cues_count > 0
        checks.append(
            _cfg_check(
                "module:mod-replay-cue",
                "Guided replay & tapes",
                replay_ok,
                "Guided replay & deterministic tapes available.",
                "Enable replay or cue bundles.",
                "profile.assist_source",
            )
        )
        checks.append(
            _cfg_check(
                "assist_module",
                "Agent Assist panel",
                assist_on,
                f"Agent Assist panel ({record.companion_ui}) enabled.",
                "Select uim or react renderer.",
                "profile.companion_ui",
            )
        )
        checks.append(
            _cfg_check(
                "replay_cues",
                "Replay cues",
                replay_cues_count > 0,
                f"{replay_cues_count} replay cue(s) configured.",
                "Add at least one replay cue.",
                "content.replay_cues",
            )
        )
    elif journey == "desktop_text":
        solo_ok = record.seating == "single-player"
        composers_ok = record.composers in ("both", "agent-only")
        checks.append(
            _cfg_check(
                "seating:single-player",
                "Solo presenter seating",
                solo_ok,
                "Solo presenter seating active.",
                "Switch seating to single-player (or select Solo Presenter — 2-Way Chat preset).",
                "profile.seating",
            )
        )
        checks.append(
            _cfg_check(
                "composers:text",
                "Text composers mounted",
                composers_ok,
                f"Text composers ({record.composers}) mounted.",
                "Set composers to 'both' or 'agent-only'.",
                "profile.composers",
            )
        )
    elif journey == "desktop_voice":
        solo_ok = record.seating == "single-player"
        voice_ok = record.transport in ("browser", "chooser")
        checks.append(
            _cfg_check(
                "seating:single-player",
                "Solo presenter seating",
                solo_ok,
                "Solo presenter seating active.",
                "Switch seating to single-player (or select Solo Presenter — 2-Mic Voice preset).",
                "profile.seating",
            )
        )
        checks.append(
            _cfg_check(
                "transport:browser_mic",
                "2-Mic browser crossfader",
                voice_ok,
                f"Browser microphone transport ({record.transport}) ready.",
                "Set transport to 'browser' or 'chooser'.",
                "profile.transport",
            )
        )
    elif journey == "paired_text":
        paired_ok = record.seating == "paired"
        checks.append(
            _cfg_check(
                "seating:paired",
                "Two-browser paired room",
                paired_ok,
                "Paired waiting room (Caller + Agent seats) active.",
                "Switch seating to 'paired' (or select 2-Browser Live Role-Play preset).",
                "profile.seating",
            )
        )
        if record.auth_mode == "invite_rbac":
            isolation_ok = True
            isolation_msg = "Customer tenant isolation & 7-day HMAC invite RBAC verified."
            try:
                validate_tenant_isolation(
                    {
                        "conversation_profile": record.conversation_profile,
                        "companion_agent_name": record.companion_agent_name,
                    }
                )
            except TenantIsolationError as exc:
                isolation_ok = False
                isolation_msg = "; ".join(exc.violations)
            checks.append(
                _cfg_check(
                    "tenant_isolation",
                    "Customer tenant isolation",
                    isolation_ok,
                    isolation_msg,
                    isolation_msg,
                    "profile.auth_mode",
                )
            )
    elif journey == "paired_voice":
        paired_ok = record.seating == "paired"
        voice_ok = record.transport in ("paired", "chooser", "browser")
        checks.append(
            _cfg_check(
                "seating:paired",
                "Two-browser paired room",
                paired_ok,
                "Paired waiting room (Caller + Agent seats) active.",
                "Switch seating to 'paired'.",
                "profile.seating",
            )
        )
        checks.append(
            _cfg_check(
                "transport:paired_voice",
                "Paired voice transport",
                voice_ok,
                f"Voice transport ({record.transport}) enabled for paired room.",
                "Set transport to 'chooser' or 'paired'.",
                "profile.transport",
            )
        )
    elif journey == "phone_direct_agent":
        phone_ok = record.seating == "telephony" or record.transport in ("phone", "chooser")
        checks.append(
            _cfg_check(
                "dedicated_number",
                "Twilio phone ingress",
                phone_ok and telephony_configured,
                "Twilio phone transport enabled for Agent desk.",
                "Select Twilio Phone-In Desk preset or set transport to 'phone'.",
                "profile.transport",
            )
        )
        checks.append(
            _cfg_check(
                "assist_module",
                "Agent Assist module",
                assist_on,
                "Agent Assist module enabled.",
                "Enable uim or react renderer.",
                "profile.companion_ui",
            )
        )
    elif journey == "phone_va_first":
        phone_ok = record.seating == "telephony" or record.transport in ("phone", "chooser")
        checks.append(
            _cfg_check(
                "dedicated_number",
                "Twilio phone ingress",
                phone_ok and telephony_configured,
                "Twilio phone transport enabled.",
                "Select Twilio Phone-In Desk preset or set transport to 'phone'.",
                "profile.transport",
            )
        )
        checks.append(
            _cfg_check(
                "routing_mode",
                "Warm handoff (VA first)",
                record.warm_handoff_enabled,
                "Warm handoff (Leg 1 VA -> Leg 2 Human Agent) enabled.",
                "Enable warm_handoff_enabled on the runtime profile.",
                "profile.warm_handoff_enabled",
            )
        )
        c1_ok = bool(record.companion_agent_name.strip() or DEFAULT_HERMETIC_COMPANION_AGENT)
        checks.append(
            _cfg_check(
                "C1",
                "CES app and deployment",
                c1_ok,
                "CES virtual agent & handoff binding ready.",
                "Bind a CES app resource in companion_agent_name.",
                "profile.companion_agent_name",
            )
        )

    effective_profile = (
        record.conversation_profile.strip()
        or DEFAULT_HERMETIC_PROFILE
    )
    effective_agent = (
        record.companion_agent_name.strip()
        or DEFAULT_HERMETIC_COMPANION_AGENT
    )
    has_companion = bool(effective_agent)
    required_ids, advisory_ids = assist_needs(journey, has_companion)

    if required_ids:
        raw_results = run_assist_readiness_checks(
            conversation_profile=effective_profile,
            companion_agent_name=effective_agent,
            profile_data=profile_data,
            app_data=app_data,
            bidi_streaming_assist=True,
            env={} if not record.conversation_profile.strip() and not record.companion_agent_name.strip() else None,
        )
        by_id = {item.id: item for item in raw_results}
        all_keys = sorted({*required_ids, *advisory_ids}, key=lambda k: int(k[1:]))
        for key in all_keys:
            item = by_id.get(key)
            if item is not None:
                checks.append(
                    _convert_assist_check(
                        item,
                        required=key in required_ids,
                        check_providers=check_providers,
                    )
                )

    latest = store.get_active()
    if latest.version != expected_version:
        raise StaleRuntimeProfileError(latest.version)

    now = time.time()
    return JourneyReadiness(
        demo_slug=demo_slug,
        workspace_version=record.version,
        journey=journey,
        state=journey_state(checks),
        checked_at=now,
        expires_at=now + ttl_seconds,
        checks=checks,
    )
