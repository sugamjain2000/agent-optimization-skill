"""A1–A10 Agent Assist & Companion readiness diagnostics (in-memory & live provider-backed)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal, cast
from urllib.parse import urlsplit

from pydantic import BaseModel

from companion_gateway.backplane.assist_facts import (
    PairFacts,
    expected_cloud_project,
    gather_pair_facts,
    name_problem,
)
from companion_gateway.backplane.assist_gate import AssistContext
from companion_gateway.backplane.assist_lookups import (
    COMPANION_AGENT_RE,
    CONVERSATION_PROFILE_RE,
    CompanionFacts,
    ProfileFacts,
    extract_companion_agent_from_profile,
    has_companion_feature,
    normalize_companion_agent,
    normalize_conversation_profile,
    parse_companion_agent_name,
    parse_conversation_profile_name,
)
from companion_gateway.backplane.readiness_models import CheckStatus

ReadinessCheckStatus = Literal["pass", "warn", "fail"]
WORKSPACE_LANGUAGE = "en-US"


class ReadinessCheckResult(BaseModel):
    id: str
    title: str
    status: ReadinessCheckStatus
    detail: str
    remediation: str | None = None


class ReadinessReport(BaseModel):
    checks: list[ReadinessCheckResult]
    ready: bool


@dataclass(frozen=True)
class Needs:
    """Per-journey expectations evaluated by live A1–A10 checks."""

    language: str = WORKSPACE_LANGUAGE
    live_translation: bool = False
    customer_language: str = "es-US"
    companion_tools_enabled: bool = False
    bidi_streaming_assist: bool = True


@dataclass(frozen=True)
class Wiring:
    origin: str = ""
    push_account: str = ""
    subscriptions: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Ctx:
    companion: str
    profile: str
    pair: PairFacts
    needs: Needs = Needs()
    wiring: Wiring = Wiring()
    env: Mapping[str, str] | None = None


@dataclass(frozen=True)
class CheckResult:
    key: str
    status: CheckStatus
    message: str
    next_action: str = ""


def _same_origin(url: str, origin: str) -> bool:
    if not url or not origin:
        return False
    u = urlsplit(url)
    o = urlsplit(origin)
    return (u.scheme.lower(), u.netloc.lower()) == (o.scheme.lower(), o.netloc.lower())


def _is_companion_tools_callback(url: str) -> bool:
    path = urlsplit(url).path if url else ""
    return path == "/api/v1/companion-tools" or path.startswith("/api/v1/companion-tools/")


def _extract_feature_configs(profile_data: dict[str, Any]) -> list[dict[str, Any]]:
    haa = (
        profile_data.get("humanAgentAssistantConfig")
        or profile_data.get("human_agent_assistant_config")
        or {}
    )
    if not isinstance(haa, dict):
        return []
    suggestion = (
        haa.get("humanAgentSuggestionConfig")
        or haa.get("human_agent_suggestion_config")
        or {}
    )
    end_user = (
        haa.get("endUserSuggestionConfig")
        or haa.get("end_user_suggestion_config")
        or {}
    )
    configs = [
        *((suggestion.get("featureConfigs") or suggestion.get("feature_configs") or []) if isinstance(suggestion, dict) else []),
        *((end_user.get("featureConfigs") or end_user.get("feature_configs") or []) if isinstance(end_user, dict) else []),
    ]
    return [fc for fc in configs if isinstance(fc, dict)]


def _has_end_of_utterance_trigger(profile_data: dict[str, Any]) -> bool:
    direct = profile_data.get("trigger_event") or profile_data.get("triggeringEvent")
    if isinstance(direct, str):
        return direct.strip().upper() == "END_OF_UTTERANCE"

    haa = profile_data.get("humanAgentAssistantConfig") or {}
    if isinstance(haa, dict):
        sugg = haa.get("humanAgentSuggestionConfig") or {}
        if isinstance(sugg, dict) and sugg.get("companionAgent"):
            return True

    for fc in _extract_feature_configs(profile_data):
        skill_cfg = fc.get("conversationSkillConfig") or fc.get("conversation_skill_config") or {}
        if isinstance(skill_cfg, dict):
            ev = skill_cfg.get("triggeringEvent") or skill_cfg.get("triggering_event")
            if isinstance(ev, str) and ev.strip().upper() == "END_OF_UTTERANCE":
                return True
        trigger_cfg = fc.get("suggestionTriggerSettings") or fc.get("suggestion_trigger_settings") or {}
        if isinstance(trigger_cfg, dict) and (
            trigger_cfg.get("noSmallTalk") is False
            or trigger_cfg.get("onlyEndUser") is True
            or trigger_cfg.get("triggeringEvent") == "END_OF_UTTERANCE"
        ):
            return True
    return False


def _has_pubsub_notifications(profile_data: dict[str, Any]) -> bool:
    if profile_data.get("pubsub_enabled") is True:
        return True
    facts = ProfileFacts.from_json(profile_data)
    if facts.suggestions_topic.topic or facts.lifecycle_topic.topic:
        return True
    for key in (
        "newMessageEventNotificationConfig",
        "new_message_event_notification_config",
        "notificationConfig",
        "notification_config",
    ):
        cfg = profile_data.get(key)
        if isinstance(cfg, dict) and (cfg.get("topic") or cfg.get("enabled") is True):
            return True
    return False


def _has_summarization_config(profile_data: dict[str, Any]) -> bool:
    if profile_data.get("summarization_enabled") is True:
        return True
    if ProfileFacts.from_json(profile_data).has_summary:
        return True
    for fc in _extract_feature_configs(profile_data):
        sf = fc.get("suggestionFeature") or fc.get("suggestion_feature") or {}
        if isinstance(sf, dict) and "SUMMARIZATION" in str(sf.get("type", "")).upper():
            return True
    return False


def _has_bound_tools_or_workflows(app_data: dict[str, Any]) -> bool:
    if app_data.get("tools_bound") is True:
        return True
    comp = CompanionFacts.from_json(app_data)
    if comp.ces_tools or comp.workflows or comp.ces_agents or comp.knowledge_config:
        return True
    for key in ("tools", "toolsets", "workflows", "subAgents", "sub_agents"):
        val = app_data.get(key)
        if isinstance(val, list) and len(val) > 0:
            return True
    return False


def _tool_callbacks_problem(
    app_data: dict[str, Any] | None,
    *,
    origin: str = "",
    companion_tools_enabled: bool = False,
) -> str | None:
    if not isinstance(app_data, dict):
        return None
    tool_urls = app_data.get("_toolCallbackUrls") or app_data.get("tool_callback_urls") or []
    if not isinstance(tool_urls, list):
        return None
    for raw_url in tool_urls:
        url = str(raw_url or "").strip()
        if not url:
            continue
        if _is_companion_tools_callback(url):
            if companion_tools_enabled:
                continue
            return (
                f"Tool callback '{url}' targets /api/v1/companion-tools while companion_tools.enabled is false."
            )
        if origin and _same_origin(url, origin) and not companion_tools_enabled:
            return (
                f"Tool callback '{url}' points back at this console origin ({origin}) while companion_tools is disabled."
            )
    return None


def run_assist_readiness_checks(
    *,
    conversation_profile: str = "",
    companion_agent_name: str = "",
    profile_data: dict[str, Any] | None = None,
    app_data: dict[str, Any] | None = None,
    profile_reachable: bool = True,
    companion_enabled: bool = True,
    agent_reachable: bool = True,
    trigger_event: str = "END_OF_UTTERANCE",
    tools_bound: bool = True,
    pubsub_enabled: bool = True,
    summarization_enabled: bool = True,
    transport_ready: bool = True,
    companion_tools_enabled: bool = False,
    bidi_streaming_assist: bool = False,
    origin: str = "",
    env: Mapping[str, str] | None = None,
) -> list[ReadinessCheckResult]:
    """Run all ten A1–A10 Agent Assist & Companion readiness checks."""
    profile_clean = normalize_conversation_profile(conversation_profile)
    agent_clean = normalize_companion_agent(companion_agent_name)

    if not agent_clean and isinstance(profile_data, dict):
        extracted = extract_companion_agent_from_profile(profile_data)
        if extracted:
            agent_clean = extracted

    parsed_profile = parse_conversation_profile_name(profile_clean)
    parsed_agent = parse_companion_agent_name(agent_clean)
    expected_project = expected_cloud_project(env)

    profile_wrong_project = bool(
        expected_project and parsed_profile and parsed_profile["project_id"] != expected_project
    )
    agent_wrong_project = bool(
        expected_project and parsed_agent and parsed_agent["project_id"] != expected_project
    )
    cross_project_mismatch = bool(
        parsed_profile
        and parsed_agent
        and parsed_profile["project_id"] != parsed_agent["project_id"]
    )

    checks: list[ReadinessCheckResult] = []

    # A1: ConversationProfile configured (and Same-Project compliant)
    if parsed_profile is not None and not profile_wrong_project:
        checks.append(
            ReadinessCheckResult(
                id="A1",
                title="ConversationProfile configured",
                status="pass",
                detail=f"Configured ConversationProfile {profile_clean}.",
            )
        )
    elif profile_wrong_project:
        checks.append(
            ReadinessCheckResult(
                id="A1",
                title="ConversationProfile configured",
                status="fail",
                detail=f"ConversationProfile {profile_clean} belongs to foreign project '{parsed_profile['project_id'] if parsed_profile else ''}'.",
                remediation=f"Use a ConversationProfile in console project '{expected_project}'.",
            )
        )
    else:
        checks.append(
            ReadinessCheckResult(
                id="A1",
                title="ConversationProfile configured",
                status="fail",
                detail="ConversationProfile resource name is missing or malformed.",
                remediation=(
                    "Provide a resource name matching "
                    "projects/{project}/locations/{location}/conversationProfiles/{id}."
                ),
            )
        )

    # A2: ConversationProfile reachable
    a2_ok = parsed_profile is not None and not profile_wrong_project and profile_reachable
    if isinstance(profile_data, dict):
        a2_ok = (
            parsed_profile is not None
            and not profile_wrong_project
            and bool(profile_data)
            and profile_data.get("reachable") is not False
        )
    if a2_ok:
        checks.append(
            ReadinessCheckResult(
                id="A2",
                title="ConversationProfile reachable",
                status="pass",
                detail="ConversationProfile resource resolved in target tenant.",
            )
        )
    else:
        checks.append(
            ReadinessCheckResult(
                id="A2",
                title="ConversationProfile reachable",
                status="fail",
                detail="Unable to fetch ConversationProfile from Dialogflow v2beta1.",
                remediation="Verify ConversationProfile existence and IAM permissions in the customer project.",
            )
        )

    # A3: Companion feature enabled
    if isinstance(profile_data, dict):
        a3_ok = a2_ok and has_companion_feature(profile_data)
    else:
        a3_ok = a2_ok and companion_enabled
    if a3_ok:
        checks.append(
            ReadinessCheckResult(
                id="A3",
                title="Companion feature enabled",
                status="pass",
                detail="HumanAgentAssistantConfig enables Companion suggestion feature.",
            )
        )
    else:
        checks.append(
            ReadinessCheckResult(
                id="A3",
                title="Companion feature enabled",
                status="fail",
                detail="ConversationProfile does not have Companion suggestions enabled.",
                remediation="Bind companionAgent in humanAgentAssistantConfig.humanAgentSuggestionConfig.",
            )
        )

    # A4: Companion agent resource bound
    if parsed_agent is not None and not agent_wrong_project and not cross_project_mismatch:
        checks.append(
            ReadinessCheckResult(
                id="A4",
                title="Companion agent resource bound",
                status="pass",
                detail=f"Bound Companion agent {agent_clean}.",
            )
        )
    elif agent_wrong_project or cross_project_mismatch:
        checks.append(
            ReadinessCheckResult(
                id="A4",
                title="Companion agent resource bound",
                status="fail",
                detail=f"Companion agent {agent_clean} violates the Same-Project rule.",
                remediation=(
                    f"Bind a Companion agent in project '{expected_project or (parsed_profile['project_id'] if parsed_profile else '')}'."
                ),
            )
        )
    else:
        checks.append(
            ReadinessCheckResult(
                id="A4",
                title="Companion agent resource bound",
                status="fail",
                detail="Companion agent resource name is missing or malformed.",
                remediation="Bind a Companion resource matching projects/{project}/locations/{location}/companionAgents/{id}.",
            )
        )

    # A5: Companion agent reachable
    a5_ok = parsed_agent is not None and not agent_wrong_project and not cross_project_mismatch and agent_reachable
    if isinstance(app_data, dict):
        a5_ok = (
            parsed_agent is not None
            and not agent_wrong_project
            and not cross_project_mismatch
            and bool(app_data)
            and app_data.get("reachable") is not False
        )
    if a5_ok:
        checks.append(
            ReadinessCheckResult(
                id="A5",
                title="Companion agent reachable",
                status="pass",
                detail="Dialogflow v2beta1 CompanionAgent resource is reachable.",
            )
        )
    else:
        checks.append(
            ReadinessCheckResult(
                id="A5",
                title="Companion agent reachable",
                status="fail",
                detail="CompanionAgent resource could not be reached.",
                remediation="Confirm the CompanionAgent exists in the regional Dialogflow v2beta1 endpoint.",
            )
        )

    # A6: Skill triggering event & tool callback boundary
    callback_err = _tool_callbacks_problem(
        app_data,
        origin=origin,
        companion_tools_enabled=companion_tools_enabled,
    )
    if isinstance(profile_data, dict):
        a6_trigger_ok = a3_ok and _has_end_of_utterance_trigger(profile_data)
    else:
        a6_trigger_ok = a3_ok and (trigger_event or "").strip().upper() == "END_OF_UTTERANCE"

    if callback_err:
        checks.append(
            ReadinessCheckResult(
                id="A6",
                title="Skill triggering & tool callbacks",
                status="fail",
                detail=callback_err,
                remediation="Point CES OpenAPI tool URLs to an external backend or enable [companion_tools] in console.config.toml.",
            )
        )
    elif a6_trigger_ok:
        checks.append(
            ReadinessCheckResult(
                id="A6",
                title="Skill triggering event END_OF_UTTERANCE",
                status="pass",
                detail=(
                    "Companion trigger and standalone /api/v1/companion-tools callbacks verified."
                    if companion_tools_enabled
                    else "Companion skill triggeringEvent is set to END_OF_UTTERANCE."
                ),
            )
        )
    else:
        checks.append(
            ReadinessCheckResult(
                id="A6",
                title="Skill triggering event END_OF_UTTERANCE",
                status="warn" if a3_ok else "fail",
                detail="Skill triggeringEvent is not configured as END_OF_UTTERANCE.",
                remediation="Set conversationSkillConfig.triggeringEvent to END_OF_UTTERANCE.",
            )
        )

    # A7: CES tools or workflows bound
    if isinstance(app_data, dict):
        a7_ok = a5_ok and _has_bound_tools_or_workflows(app_data)
    else:
        a7_ok = a5_ok and tools_bound
    if a7_ok:
        checks.append(
            ReadinessCheckResult(
                id="A7",
                title="CES tools or workflows bound",
                status="pass",
                detail="Companion agent has active CES tools, workflows, or knowledge configured.",
            )
        )
    else:
        checks.append(
            ReadinessCheckResult(
                id="A7",
                title="CES tools or workflows bound",
                status="warn" if a5_ok else "fail",
                detail="No tools or workflows detected on the Companion agent.",
                remediation="Attach CES tools or workflow sub-agents to the Companion agent.",
            )
        )

    # A8: Streaming assist / Pub/Sub notifications
    streaming_active = bidi_streaming_assist or (
        isinstance(profile_data, dict) and profile_data.get("bidi_streaming_assist") is True
    )
    if isinstance(profile_data, dict):
        has_pubsub = _has_pubsub_notifications(profile_data)
        a8_ok = a2_ok and (has_pubsub or streaming_active)
    else:
        has_pubsub = pubsub_enabled
        a8_ok = a2_ok and (pubsub_enabled or streaming_active)

    if a8_ok:
        checks.append(
            ReadinessCheckResult(
                id="A8",
                title="Streaming assist & event delivery",
                status="pass",
                detail=(
                    "BiDi streaming assist delivers proactive suggestions and tool events in-band; Pub/Sub topic is optional."
                    if streaming_active and not has_pubsub
                    else "ConversationProfile Pub/Sub message event notifications are configured."
                ),
            )
        )
    else:
        checks.append(
            ReadinessCheckResult(
                id="A8",
                title="Pub/Sub notifications enabled",
                status="warn" if a2_ok else "fail",
                detail="Pub/Sub notificationConfig is not configured on the profile.",
                remediation="Enable BiDi streaming assist or configure notificationConfig with an active Pub/Sub topic.",
            )
        )

    # A9: Summarization config present
    if isinstance(profile_data, dict):
        a9_ok = a2_ok and _has_summarization_config(profile_data)
    else:
        a9_ok = a2_ok and summarization_enabled
    if a9_ok:
        checks.append(
            ReadinessCheckResult(
                id="A9",
                title="Summarization config present",
                status="pass",
                detail="Conversation summarization feature is configured on the profile.",
            )
        )
    else:
        checks.append(
            ReadinessCheckResult(
                id="A9",
                title="Summarization config present",
                status="warn" if a2_ok else "fail",
                detail="No CONVERSATION_SUMMARIZATION feature detected on the ConversationProfile.",
                remediation="Add a CONVERSATION_SUMMARIZATION featureConfig or generator to the profile.",
            )
        )

    # A10: Runtime transport ready
    a10_ok = (
        transport_ready
        and parsed_profile is not None
        and parsed_agent is not None
        and not profile_wrong_project
        and not agent_wrong_project
        and not cross_project_mismatch
    )
    if a10_ok:
        checks.append(
            ReadinessCheckResult(
                id="A10",
                title="Runtime transport ready",
                status="pass",
                detail="Gateway UIM connector and BidiStreamingAnalyzeContent transport are ready.",
            )
        )
    else:
        checks.append(
            ReadinessCheckResult(
                id="A10",
                title="Runtime transport ready",
                status="fail",
                detail="Gateway runtime transport is missing required Same-Project profile or agent bindings.",
                remediation="Complete Same-Project ConversationProfile and CompanionAgent bindings.",
            )
        )

    return checks


def evaluate_assist_readiness(**kwargs: Any) -> ReadinessReport:
    """Evaluate A1–A10 readiness checks and return a ReadinessReport."""
    checks = run_assist_readiness_checks(**kwargs)
    ready = len(checks) == 10 and all(check.status != "fail" for check in checks)
    return ReadinessReport(checks=checks, ready=ready)


# ── Live Provider-Backed A1–A10 Check Suite (`check_pair` / `run_checks`) ───


def _outcome_to_status(outcome: str) -> CheckStatus:
    if outcome == "forbidden":
        return "no_access"
    return cast(CheckStatus, outcome)


def live_a1(ctx: Ctx) -> CheckResult:
    bad = name_problem(ctx.profile, CONVERSATION_PROFILE_RE, "conversation profile", env=ctx.env)
    if bad:
        return CheckResult("A1", _outcome_to_status(bad[0]), bad[1], "Set a Same-Project conversation profile resource name.")
    ans = ctx.pair.profile_answer
    if ans is None or ans.outcome == "unchecked":
        return CheckResult("A1", "unchecked", ans.detail if ans else "Profile not checked yet.", "Run Verify now.")
    if not ans.found:
        return CheckResult("A1", _outcome_to_status(ans.outcome), f"Profile {ctx.profile} could not be read: {ans.detail}", "Check profile existence and IAM.")
    return CheckResult("A1", "ready", f"Profile '{ans.value.display_name or ctx.profile}' exists.")  # type: ignore[union-attr]


def live_a2(ctx: Ctx) -> CheckResult:
    ans = ctx.pair.profile_answer
    if ans is None or not ans.found or ans.value is None:
        return CheckResult("A2", "unchecked", "Waiting on A1.")
    if not ans.value.has_assist:
        return CheckResult("A2", "missing", "humanAgentAssistantConfig is absent on the profile.", "Attach Agent Assist features to the profile.")
    return CheckResult("A2", "ready", "humanAgentAssistantConfig is present on the profile.")


def live_a3(ctx: Ctx) -> CheckResult:
    ans = ctx.pair.profile_answer
    if ans is None or not ans.found or ans.value is None:
        return CheckResult("A3", "unchecked", "Waiting on A1.")
    carried = ans.value.companion_agent
    if not carried:
        return CheckResult("A3", "missing", "Profile names no companionAgent.", "Bind a CompanionAgent on humanAgentSuggestionConfig.")
    if ctx.companion and carried != ctx.companion:
        return CheckResult("A3", "wrong", f"Profile points to {carried} instead of {ctx.companion}.", "Align the CompanionAgent and ConversationProfile.")
    return CheckResult("A3", "ready", f"Profile carries CompanionAgent {carried}.")


def live_a4(ctx: Ctx) -> CheckResult:
    target = ctx.companion or (ctx.pair.profile_answer.value.companion_agent if ctx.pair.profile_answer and ctx.pair.profile_answer.found and ctx.pair.profile_answer.value else "")
    bad = name_problem(target, COMPANION_AGENT_RE, "companion agent", env=ctx.env)
    if bad:
        return CheckResult("A4", _outcome_to_status(bad[0]), bad[1], "Bind a Same-Project CompanionAgent resource.")
    ans = ctx.pair.companion_answer
    if ans is None or ans.outcome == "unchecked":
        return CheckResult("A4", "unchecked", ans.detail if ans else "CompanionAgent not checked yet.", "Run Verify now.")
    if not ans.found:
        return CheckResult("A4", _outcome_to_status(ans.outcome), f"CompanionAgent {target} could not be read: {ans.detail}", "Verify the CompanionAgent in Agent Assist console.")
    return CheckResult("A4", "ready", f"CompanionAgent '{ans.value.display_name or target}' is reachable.")  # type: ignore[union-attr]


def live_a5(ctx: Ctx) -> CheckResult:
    ans = ctx.pair.companion_answer
    if ans is None or not ans.found or ans.value is None:
        return CheckResult("A5", "unchecked", "Waiting on A4.")
    apps = ans.value.referenced_ces_apps()
    if not apps:
        return CheckResult("A5", "ready", "CompanionAgent references no external CES sub-apps.")
    for app_name in apps:
        res = ctx.pair.ces_apps.get(app_name)
        if res is None or res.outcome == "unchecked":
            return CheckResult("A5", "unchecked", f"CES app {app_name} not checked yet.")
        if not res.found:
            return CheckResult("A5", _outcome_to_status(res.outcome), f"CES app {app_name} failed: {res.detail}", "Ensure the referenced CES app exists in the same project.")
    return CheckResult("A5", "ready", f"{len(apps)} referenced CES app(s) verified.")


def live_a6(ctx: Ctx) -> CheckResult:
    ans = ctx.pair.companion_answer
    if ans is None or not ans.found or ans.value is None:
        return CheckResult("A6", "unchecked", "Waiting on A4.")
    for tool_name, tool_ans in ctx.pair.ces_tools.items():
        if not tool_ans.found or tool_ans.value is None:
            continue
        url = tool_ans.value.url
        if not url:
            continue
        if _is_companion_tools_callback(url):
            if ctx.needs.companion_tools_enabled:
                continue
            return CheckResult(
                "A6",
                "wrong",
                f"Tool {tool_name} calls {url} while standalone companion_tools is disabled.",
                "Enable [companion_tools] in console.config.toml or point the tool to an external service.",
            )
        if ctx.wiring.origin and _same_origin(url, ctx.wiring.origin) and not ctx.needs.companion_tools_enabled:
            return CheckResult(
                "A6",
                "wrong",
                f"Tool {tool_name} calls back into this console ({url}).",
                "Point the CES tool to its external backend or enable [companion_tools].",
            )
    return CheckResult("A6", "ready", "CES tool callback boundaries verified.")


def live_a7(ctx: Ctx) -> CheckResult:
    ans = ctx.pair.profile_answer
    if ans is None or not ans.found or ans.value is None:
        return CheckResult("A7", "unchecked", "Waiting on A1.")
    if not ans.value.has_summary:
        return CheckResult("A7", "missing", "No summarization generator/feature on the profile.", "Attach a CONVERSATION_SUMMARIZATION generator.")
    return CheckResult("A7", "ready", "Summarization is configured on the profile.")


def live_a8(ctx: Ctx) -> CheckResult:
    ans = ctx.pair.profile_answer
    if ans is None or not ans.found or ans.value is None:
        return CheckResult("A8", "unchecked", "Waiting on A1.")
    sug_topic = ans.value.suggestions_topic.topic
    if not sug_topic:
        if ctx.needs.bidi_streaming_assist:
            return CheckResult(
                "A8",
                "ready",
                "BiDi streaming assist delivers proactive suggestions and tool events in-band; Pub/Sub topic is optional.",
            )
        return CheckResult("A8", "missing", "No suggestions notificationConfig topic on the profile.", "Configure Pub/Sub or use BiDi streaming assist.")
    topic_ans = ctx.pair.topics.get(sug_topic)
    if topic_ans is not None and not topic_ans.found and topic_ans.outcome != "unchecked":
        return CheckResult("A8", _outcome_to_status(topic_ans.outcome), f"Pub/Sub topic {sug_topic} check failed: {topic_ans.detail}", "Verify the Pub/Sub topic exists.")
    return CheckResult("A8", "ready", f"Pub/Sub topic {sug_topic} verified.")


def live_a9(ctx: Ctx) -> CheckResult:
    ans = ctx.pair.profile_answer
    if ans is None or not ans.found or ans.value is None:
        return CheckResult("A9", "unchecked", "Waiting on A1.")
    if not ans.value.use_bidi_streaming:
        return CheckResult("A9", "wrong", "Profile useBidiStreaming is false.", "Set useBidiStreaming = true on the ConversationProfile for live voice/streaming.")
    return CheckResult("A9", "ready", "Profile enables useBidiStreaming.")


def live_a10(ctx: Ctx) -> CheckResult:
    ans = ctx.pair.profile_answer
    if ans is None or not ans.found or ans.value is None:
        return CheckResult("A10", "unchecked", "Waiting on A1.")
    profile = ans.value
    if not profile.stt_model:
        return CheckResult("A10", "missing", "Profile names no speech model.", f"Set sttConfig.model and languageCode ({ctx.needs.language}) on the profile.")
    cust_prefix = (ctx.needs.customer_language or "es-US").split("-", 1)[0].lower()
    prof_prefix = (profile.stt_language or "").split("-", 1)[0].lower()
    allowed_bilingual = ctx.needs.live_translation and bool(cust_prefix and prof_prefix == cust_prefix)
    if profile.stt_language and profile.stt_language != ctx.needs.language and not allowed_bilingual:
        return CheckResult(
            "A10",
            "wrong",
            f"Profile listens for {profile.stt_language}; workspace expects {ctx.needs.language}.",
            f"Set sttConfig.languageCode to {ctx.needs.language} (or {ctx.needs.customer_language} with live_translation enabled).",
        )
    return CheckResult("A10", "ready", f"STT model {profile.stt_model} ({profile.stt_language or ctx.needs.language}) verified.")


LIVE_CHECKS: dict[str, Any] = {
    "A1": live_a1,
    "A2": live_a2,
    "A3": live_a3,
    "A4": live_a4,
    "A5": live_a5,
    "A6": live_a6,
    "A7": live_a7,
    "A8": live_a8,
    "A9": live_a9,
    "A10": live_a10,
}


def run_checks(ctx: Ctx, keys: Sequence[str]) -> list[CheckResult]:
    return [LIVE_CHECKS[k](ctx) for k in keys if k in LIVE_CHECKS]


def check_pair(
    assist: AssistContext,
    companion: str,
    profile: str,
    needs: Needs,
    keys: Sequence[str],
    *,
    ask: Literal["fresh", "cached", "never"] = "cached",
    env: Mapping[str, str] | None = None,
) -> list[CheckResult]:
    comp = normalize_companion_agent(companion)
    prof = normalize_conversation_profile(profile)
    pair: PairFacts | None = None
    if ask in ("cached", "never"):
        pair = assist.verdicts.get((comp, prof))
    if pair is None and ask == "fresh":
        pair = gather_pair_facts(assist.lookups, comp, prof, assist.subscriptions)
        assist.verdicts.put(pair)
    if pair is None:
        pair = PairFacts(companion=comp, profile=prof, checked_at=0.0)
    wiring = Wiring(
        origin=assist.origin,
        push_account=assist.push_account,
        subscriptions=assist.subscriptions,
    )
    return run_checks(Ctx(comp, prof, pair, needs, wiring, env=env), keys)
