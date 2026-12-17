"""Tests for Wave 1 A1: Backplane live doctor, Same-Project HTTP 422 guard, and warm-handoff profile toggle."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from companion_gateway.backplane.assist_checks import evaluate_assist_readiness
from companion_gateway.backplane.assist_facts import (
    SameProjectViolationError,
    validate_same_project_pair,
)
from companion_gateway.backplane.assist_lookups import (
    Answer,
    CompanionFacts,
    ProfileFacts,
    extract_companion_agent_from_profile,
    normalize_companion_agent,
    normalize_conversation_profile,
)
from companion_gateway.backplane.routes import build_backplane_router
from companion_gateway.backplane.runtime_profile import RuntimeProfileStore
from companion_gateway.config import SurfaceConfig
from companion_gateway.runtime.documents import InMemoryDocumentBackend


def test_normalize_console_urls_and_same_project_guard() -> None:
    comp_url = (
        "https://agentassist.cloud.google.com/projects/cymbal-demo/"
        "locations/global/companionAgents/cymbal-companion"
    )
    prof_url = (
        "https://agentassist.cloud.google.com/projects/cymbal-demo/"
        "locations/us-central1/conversationProfiles/cymbal-profile"
    )
    assert normalize_companion_agent(comp_url) == (
        "projects/cymbal-demo/locations/global/companionAgents/cymbal-companion"
    )
    assert normalize_conversation_profile(prof_url) == (
        "projects/cymbal-demo/locations/us-central1/conversationProfiles/cymbal-profile"
    )

    validate_same_project_pair(
        companion_agent_name=comp_url,
        conversation_profile=prof_url,
        env={"GECX_CLOUD_PROJECT": "cymbal-demo"},
    )

    with pytest.raises(SameProjectViolationError) as exc_info:
        validate_same_project_pair(
            companion_agent_name="projects/other-project/locations/global/apps/foreign-app",
            conversation_profile="projects/cymbal-demo/locations/us/conversationProfiles/local-prof",
            env={"GECX_CLOUD_PROJECT": "cymbal-demo"},
        )
    assert exc_info.value.field_name == "companion_agent_name"
    assert exc_info.value.resource_project == "other-project"
    assert exc_info.value.expected_project == "cymbal-demo"


def test_backplane_routes_enforce_same_project_422_and_persist_warm_handoff(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GECX_CLOUD_PROJECT", "cymbal-demo")
    backend = InMemoryDocumentBackend()
    store = RuntimeProfileStore(
        backend,
        default_surface=SurfaceConfig(),
        default_companion_ui="react",
        default_conversation_profile="",
    )
    app = FastAPI()
    app.include_router(build_backplane_router(profile_store=store))
    client = TestClient(app)

    initial = client.get("/api/v1/backplane/runtime-profile").json()
    assert initial["warm_handoff_enabled"] is False

    bad_put = client.put(
        "/api/v1/backplane/runtime-profile",
        json={
            "expected_version": initial["version"],
            "conversation_profile": "projects/other-project/locations/us/conversationProfiles/foreign-prof",
            "warm_handoff_enabled": True,
        },
    )
    assert bad_put.status_code == 422
    assert bad_put.json()["code"] == "SAME_PROJECT_REQUIRED"
    assert bad_put.json()["field"] == "conversation_profile"

    bad_resolve = client.post(
        "/api/v1/backplane/companion-binding/resolve",
        json={
            "companion_agent_name": "projects/other-project/locations/global/companionAgents/foreign-comp",
        },
    )
    assert bad_resolve.status_code == 422
    assert bad_resolve.json()["code"] == "SAME_PROJECT_REQUIRED"

    good_put = client.put(
        "/api/v1/backplane/runtime-profile",
        json={
            "expected_version": initial["version"],
            "conversation_profile": "projects/cymbal-demo/locations/us/conversationProfiles/cymbal-prof",
            "companion_agent_name": "projects/cymbal-demo/locations/global/companionAgents/cymbal-comp",
            "warm_handoff_enabled": True,
        },
    )
    assert good_put.status_code == 200
    saved = good_put.json()
    assert saved["warm_handoff_enabled"] is True
    assert saved["conversation_profile"].startswith("projects/cymbal-demo/")


def test_assist_readiness_bidi_streaming_makes_pubsub_advisory() -> None:
    profile_payload = {
        "name": "projects/cymbal-demo/locations/us/conversationProfiles/cymbal-prof",
        "languageCode": "en-US",
        "humanAgentAssistantConfig": {
            "humanAgentSuggestionConfig": {
                "featureConfigs": [
                    {
                        "suggestionFeature": {"type": "COMPANION"},
                        "suggestionTriggerSettings": {"noSmalltalk": False},
                        "conversationModelConfig": {
                            "model": "projects/cymbal-demo/locations/global/apps/cymbal-comp"
                        },
                    },
                    {
                        "suggestionFeature": {"type": "CONVERSATION_SUMMARIZATION"},
                        "generator": "projects/cymbal-demo/locations/us/generators/sum-v5",
                    },
                ]
            }
        },
    }
    assert (
        extract_companion_agent_from_profile(profile_payload)
        == "projects/cymbal-demo/locations/global/apps/cymbal-comp"
    )

    report = evaluate_assist_readiness(
        conversation_profile="projects/cymbal-demo/locations/us/conversationProfiles/cymbal-prof",
        companion_agent_name="projects/cymbal-demo/locations/global/apps/cymbal-comp",
        profile_data=profile_payload,
        app_data={
            "name": "projects/cymbal-demo/locations/global/apps/cymbal-comp",
            "rootAgent": "projects/cymbal-demo/locations/global/apps/cymbal-comp/agents/root",
        },
        pubsub_enabled=False,
        bidi_streaming_assist=True,
    )
    assert report.ready is True
    by_id = {c.id: c for c in report.checks}
    assert by_id["A7"].status in {"pass", "warn"}

    # Verify typed Answer / ProfileFacts / CompanionFacts dataclasses remain constructible
    pf = ProfileFacts.from_json(profile_payload)
    assert pf.has_assist is True
    assert pf.has_summary is True
    cf = CompanionFacts.from_json(
        {
            "name": "projects/cymbal-demo/locations/global/apps/cymbal-comp",
            "displayName": "Cymbal Companion",
        }
    )
    ans_pf = Answer(outcome="ready", value=pf)
    ans_cf = Answer(outcome="ready", value=cf)
    assert ans_pf.found is True and ans_pf.value is pf
    assert ans_cf.found is True and ans_cf.value is cf
