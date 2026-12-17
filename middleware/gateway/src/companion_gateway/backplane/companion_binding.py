"""Companion Agent (`companionAgents/{id}`) <-> Dialogflow ConversationProfile binding resolver."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Literal

from pydantic import BaseModel, Field

from companion_gateway.backplane.assist_facts import validate_same_project_pair
from companion_gateway.backplane.assist_lookups import (
    AssistLookups,
    LookupProblem,
    ProfileFacts,
    extract_companion_agent_from_profile,
    fetch_companion_agent,
    fetch_conversation_profile,
    find_companion_profiles_for_agent,
    normalize_companion_agent,
    normalize_conversation_profile,
    parse_companion_agent_name,
    parse_conversation_profile_name,
)

MatchStatus = Literal["matched", "created", "multiple", "unmatched", "invalid"]


class CompanionBindingResolution(BaseModel):
    companion_agent_name: str = ""
    conversation_profile: str = ""
    match_status: MatchStatus = "unmatched"
    candidate_profiles: list[str] = Field(default_factory=list)
    detail: str = ""
    display_name: str = ""
    project_id: str = ""
    location: str = ""
    app_id: str = ""
    profile_features: list[str] = Field(default_factory=list)
    profile_missing_features: list[str] = Field(default_factory=list)


def _profile_feature_summary(raw: Mapping[str, Any]) -> tuple[list[str], list[str]]:
    facts = ProfileFacts.from_json(dict(raw))
    present: list[str] = []
    missing: list[str] = []
    if facts.companion_agent or facts.has_assist:
        present.append("companion")
    else:
        missing.append("companion")
    if facts.has_summary:
        present.append("summarization")
    else:
        missing.append("summarization")
    if facts.has_translation:
        present.append("translation")
    if facts.use_bidi_streaming:
        present.append("bidi_streaming")
    return present, missing


def _filter_candidate_profiles(
    companion_agent_name: str,
    raw_profiles: Sequence[dict[str, Any] | str],
) -> tuple[list[str], str, list[str], list[str]]:
    candidates: list[str] = []
    display_name = ""
    features: list[str] = []
    missing: list[str] = []
    target = normalize_companion_agent(companion_agent_name)

    for item in raw_profiles:
        if isinstance(item, str):
            name = normalize_conversation_profile(item)
            if name and name not in candidates:
                candidates.append(name)
            continue
        if not isinstance(item, dict):
            continue
        name = normalize_conversation_profile(str(item.get("name", "")))
        if not name:
            continue
        bound = extract_companion_agent_from_profile(item)
        if bound is not None and target and bound != target:
            continue
        if name not in candidates:
            candidates.append(name)
        if not display_name and isinstance(item.get("displayName"), str):
            display_name = item["displayName"].strip()
        if not features and not missing:
            features, missing = _profile_feature_summary(item)
    return candidates, display_name, features, missing


async def resolve_companion_binding(
    companion_agent_name: str = "",
    conversation_profile: str = "",
    *,
    profiles: Sequence[dict[str, Any] | str] | None = None,
    token: str | None = None,
    lookups: AssistLookups | None = None,
    env: Mapping[str, str] | None = None,
) -> CompanionBindingResolution:
    """Resolve the pairing between a Dialogflow v2beta1 CompanionAgent and a ConversationProfile."""
    agent_clean = normalize_companion_agent(companion_agent_name)
    profile_clean = normalize_conversation_profile(conversation_profile)

    parsed_agent = parse_companion_agent_name(agent_clean) if agent_clean else None
    parsed_profile = parse_conversation_profile_name(profile_clean) if profile_clean else None

    if not agent_clean and not profile_clean:
        return CompanionBindingResolution(
            companion_agent_name="",
            conversation_profile="",
            match_status="invalid",
            detail="Provide a Companion Agent resource name or a ConversationProfile resource name.",
        )

    if agent_clean and parsed_agent is None:
        return CompanionBindingResolution(
            companion_agent_name=agent_clean,
            conversation_profile=profile_clean,
            match_status="invalid",
            detail=(
                "Companion agent resource name must match "
                "projects/{project}/locations/{location}/companionAgents/{id}."
            ),
        )

    if profile_clean and parsed_profile is None:
        return CompanionBindingResolution(
            companion_agent_name=agent_clean,
            conversation_profile=profile_clean,
            match_status="invalid",
            detail=(
                "ConversationProfile resource name must match "
                "projects/{project}/locations/{location}/conversationProfiles/{profile}."
            ),
        )

    validate_same_project_pair(
        companion_agent_name=agent_clean,
        conversation_profile=profile_clean,
        env=env,
    )

    if parsed_agent is not None:
        project_id = parsed_agent["project_id"]
        location = parsed_agent["location"]
        app_id = parsed_agent["app_id"]
        display_name = ""
        features: list[str] = []
        missing: list[str] = []

        if profiles is not None:
            candidates, display_name, features, missing = _filter_candidate_profiles(agent_clean, profiles)
        elif lookups is not None:
            try:
                listed = lookups.list_profiles(project_id, location)
            except LookupProblem:
                listed = []
            candidates, display_name, features, missing = _filter_candidate_profiles(agent_clean, listed)
            if not display_name:
                try:
                    comp_doc = lookups.companion(agent_clean)
                    if isinstance(comp_doc.get("displayName"), str):
                        display_name = comp_doc["displayName"].strip()
                except LookupProblem:
                    pass
        else:
            discovered = await find_companion_profiles_for_agent(agent_clean, token=token)
            candidates, display_name, features, missing = _filter_candidate_profiles(agent_clean, discovered)
            if not display_name and token:
                app_data = await fetch_companion_agent(agent_clean, token=token)
                if isinstance(app_data, dict) and isinstance(app_data.get("displayName"), str):
                    display_name = app_data["displayName"].strip()

        if len(candidates) == 1:
            return CompanionBindingResolution(
                companion_agent_name=agent_clean,
                conversation_profile=candidates[0],
                match_status="matched",
                candidate_profiles=candidates,
                detail=f"Matched ConversationProfile {candidates[0]}.",
                display_name=display_name or app_id,
                project_id=project_id,
                location=location,
                app_id=app_id,
                profile_features=features,
                profile_missing_features=missing,
            )

        if len(candidates) > 1:
            if profile_clean and profile_clean in candidates:
                return CompanionBindingResolution(
                    companion_agent_name=agent_clean,
                    conversation_profile=profile_clean,
                    match_status="matched",
                    candidate_profiles=candidates,
                    detail=f"Selected ConversationProfile {profile_clean} from {len(candidates)} candidates.",
                    display_name=display_name or app_id,
                    project_id=project_id,
                    location=location,
                    app_id=app_id,
                    profile_features=features,
                    profile_missing_features=missing,
                )
            return CompanionBindingResolution(
                companion_agent_name=agent_clean,
                conversation_profile=candidates[0],
                match_status="multiple",
                candidate_profiles=candidates,
                detail=f"Found {len(candidates)} ConversationProfiles targeting this Companion agent; select one.",
                display_name=display_name or app_id,
                project_id=project_id,
                location=location,
                app_id=app_id,
                profile_features=features,
                profile_missing_features=missing,
            )

        if profile_clean and profiles is None and lookups is None:
            return CompanionBindingResolution(
                companion_agent_name=agent_clean,
                conversation_profile=profile_clean,
                match_status="matched",
                candidate_profiles=[profile_clean],
                detail=f"Bound to explicitly provided ConversationProfile {profile_clean}.",
                display_name=display_name or app_id,
                project_id=project_id,
                location=location,
                app_id=app_id,
            )

        return CompanionBindingResolution(
            companion_agent_name=agent_clean,
            conversation_profile=profile_clean,
            match_status="unmatched",
            candidate_profiles=[],
            detail="No ConversationProfile currently references this Companion agent.",
            display_name=display_name or app_id,
            project_id=project_id,
            location=location,
            app_id=app_id,
        )

    assert parsed_profile is not None
    project_id = parsed_profile["project_id"]
    location = parsed_profile["location"]
    bound_agent: str | None = None
    display_name = ""
    features = []
    missing = []

    if profiles is not None:
        for item in profiles:
            if isinstance(item, dict) and normalize_conversation_profile(str(item.get("name", ""))) == profile_clean:
                bound_agent = extract_companion_agent_from_profile(item)
                if isinstance(item.get("displayName"), str):
                    display_name = item["displayName"].strip()
                features, missing = _profile_feature_summary(item)
                break
    elif lookups is not None:
        try:
            prof_doc = lookups.profile(profile_clean)
            bound_agent = extract_companion_agent_from_profile(prof_doc)
            if isinstance(prof_doc.get("displayName"), str):
                display_name = prof_doc["displayName"].strip()
            features, missing = _profile_feature_summary(prof_doc)
        except LookupProblem:
            pass
    elif token:
        prof_doc_async = await fetch_conversation_profile(profile_clean, token=token)
        if isinstance(prof_doc_async, dict):
            bound_agent = extract_companion_agent_from_profile(prof_doc_async)
            if isinstance(prof_doc_async.get("displayName"), str):
                display_name = prof_doc_async["displayName"].strip()
            features, missing = _profile_feature_summary(prof_doc_async)

    if bound_agent:
        validate_same_project_pair(
            companion_agent_name=bound_agent,
            conversation_profile=profile_clean,
            env=env,
        )
        parsed_bound = parse_companion_agent_name(bound_agent) or {}
        return CompanionBindingResolution(
            companion_agent_name=bound_agent,
            conversation_profile=profile_clean,
            match_status="matched",
            candidate_profiles=[profile_clean],
            detail=f"Extracted Companion agent {bound_agent} from ConversationProfile.",
            display_name=display_name,
            project_id=parsed_bound.get("project_id", project_id),
            location=parsed_bound.get("location", location),
            app_id=parsed_bound.get("app_id", ""),
            profile_features=features,
            profile_missing_features=missing,
        )

    if profiles is not None or lookups is not None:
        return CompanionBindingResolution(
            companion_agent_name="",
            conversation_profile=profile_clean,
            match_status="unmatched",
            candidate_profiles=[profile_clean],
            detail="ConversationProfile does not contain a Companion agent binding.",
            display_name=display_name,
            project_id=project_id,
            location=location,
            profile_features=features,
            profile_missing_features=missing,
        )

    return CompanionBindingResolution(
        companion_agent_name="",
        conversation_profile=profile_clean,
        match_status="matched",
        candidate_profiles=[profile_clean],
        detail=f"Using ConversationProfile {profile_clean}.",
        display_name=display_name,
        project_id=project_id,
        location=location,
    )
