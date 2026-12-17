"""Tests for Backplane Companion CES agent binding resolution and A1–A10 readiness checks."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from companion_gateway.backplane import (
    evaluate_assist_readiness,
    parse_companion_agent_name,
    parse_conversation_profile_name,
    resolve_companion_binding,
)
from companion_gateway.config import ConsoleConfig
from companion_gateway.main import create_app


def test_resource_name_parsers() -> None:
    agent = parse_companion_agent_name(
        "projects/acme-customer-prod/locations/us-central1/apps/companion-app-1"
    )
    assert agent == {
        "project_id": "acme-customer-prod",
        "location": "us-central1",
        "app_id": "companion-app-1",
    }
    assert parse_companion_agent_name("invalid/resource") is None

    profile = parse_conversation_profile_name(
        "projects/acme-customer-prod/locations/us-central1/conversationProfiles/prof-1"
    )
    assert profile == {
        "project_id": "acme-customer-prod",
        "location": "us-central1",
        "profile_id": "prof-1",
    }
    assert parse_conversation_profile_name("projects/acme/apps/1") is None


@pytest.mark.asyncio
async def test_resolve_companion_binding_single_multiple_unmatched_and_invalid() -> None:
    agent_name = "projects/acme-customer-prod/locations/us-central1/apps/comp-01"
    prof_1 = "projects/acme-customer-prod/locations/us-central1/conversationProfiles/prof-01"
    prof_2 = "projects/acme-customer-prod/locations/us-central1/conversationProfiles/prof-02"

    # 1. Invalid inputs
    invalid_res = await resolve_companion_binding(companion_agent_name="bad-agent-path")
    assert invalid_res.match_status == "invalid"

    # 2. Single matching profile -> matched
    single_res = await resolve_companion_binding(
        companion_agent_name=agent_name,
        profiles=[
            {
                "name": prof_1,
                "displayName": "Acme Companion Profile",
                "humanAgentAssistantConfig": {
                    "humanAgentSuggestionConfig": {
                        "featureConfigs": [
                            {"conversationModelConfig": {"model": agent_name}}
                        ]
                    }
                },
            }
        ],
    )
    assert single_res.match_status == "matched"
    assert single_res.conversation_profile == prof_1
    assert single_res.candidate_profiles == [prof_1]

    # 3. Multiple matching profiles -> multiple (until one is selected)
    multi_res = await resolve_companion_binding(
        companion_agent_name=agent_name,
        profiles=[{"name": prof_1}, {"name": prof_2}],
    )
    assert multi_res.match_status == "multiple"
    assert multi_res.candidate_profiles == [prof_1, prof_2]

    selected_res = await resolve_companion_binding(
        companion_agent_name=agent_name,
        conversation_profile=prof_2,
        profiles=[{"name": prof_1}, {"name": prof_2}],
    )
    assert selected_res.match_status == "matched"
    assert selected_res.conversation_profile == prof_2

    # 4. Zero matching profiles -> unmatched
    unmatched_res = await resolve_companion_binding(
        companion_agent_name=agent_name,
        profiles=[],
    )
    assert unmatched_res.match_status == "unmatched"
    assert unmatched_res.candidate_profiles == []


def test_a1_through_a10_readiness_diagnostics_and_http_endpoints() -> None:
    agent_name = "projects/acme-customer-prod/locations/us-central1/apps/comp-01"
    prof_name = "projects/acme-customer-prod/locations/us-central1/conversationProfiles/prof-01"

    full_report = evaluate_assist_readiness(
        conversation_profile=prof_name,
        companion_agent_name=agent_name,
    )
    assert [c.id for c in full_report.checks] == [
        "A1",
        "A2",
        "A3",
        "A4",
        "A5",
        "A6",
        "A7",
        "A8",
        "A9",
        "A10",
    ]
    assert full_report.ready is True
    assert all(c.status == "pass" for c in full_report.checks)

    # Missing resources -> fail
    failed_report = evaluate_assist_readiness(
        conversation_profile="",
        companion_agent_name="",
    )
    assert failed_report.ready is False
    by_id = {c.id: c for c in failed_report.checks}
    assert by_id["A1"].status == "fail"
    assert by_id["A4"].status == "fail"
    assert by_id["A10"].status == "fail"

    # Partial profile_data missing Pub/Sub and Summarization -> warn on A8/A9, ready remains True
    partial_report = evaluate_assist_readiness(
        conversation_profile=prof_name,
        companion_agent_name=agent_name,
        profile_data={
            "name": prof_name,
            "humanAgentAssistantConfig": {
                "humanAgentSuggestionConfig": {
                    "featureConfigs": [
                        {
                            "conversationModelConfig": {"model": agent_name},
                            "conversationSkillConfig": {"triggeringEvent": "END_OF_UTTERANCE"},
                        }
                    ]
                }
            },
        },
        app_data={"name": agent_name, "tools": ["lookup_order"]},
    )
    partial_by_id = {c.id: c for c in partial_report.checks}
    assert partial_by_id["A1"].status == "pass"
    assert partial_by_id["A3"].status == "pass"
    assert partial_by_id["A6"].status == "pass"
    assert partial_by_id["A7"].status == "pass"
    assert partial_by_id["A8"].status == "warn"
    assert partial_by_id["A9"].status == "warn"
    assert partial_report.ready is True

    # Verify FastAPI HTTP endpoints
    app = create_app(ConsoleConfig())
    with TestClient(app) as client:
        bind_resp = client.post(
            "/api/v1/backplane/companion-binding/resolve",
            json={
                "companion_agent_name": agent_name,
                "profiles": [{"name": prof_name}],
            },
        )
        assert bind_resp.status_code == 200
        assert bind_resp.json()["match_status"] == "matched"
        assert bind_resp.json()["conversation_profile"] == prof_name

        ready_resp = client.post(
            "/api/v1/backplane/readiness",
            json={
                "conversation_profile": prof_name,
                "companion_agent_name": agent_name,
            },
        )
        assert ready_resp.status_code == 200
        body = ready_resp.json()
        assert body["ready"] is True
        assert len(body["checks"]) == 10


def test_journey_readiness_matrix_and_staleness_on_profile_update() -> None:
    from companion_gateway.backplane import ALL_JOURNEYS, assist_needs

    req_text, adv_text = assist_needs("desktop_text", has_companion=True)
    assert req_text == ["A1", "A2", "A3", "A4", "A5", "A6"]
    assert adv_text == ["A7", "A8"]

    req_voice, _ = assist_needs("paired_voice", has_companion=True)
    assert req_voice == ["A1", "A2", "A3", "A4", "A5", "A6", "A9", "A10"]

    req_replay, adv_replay = assist_needs("replay_cockpit", has_companion=True)
    assert req_replay == []
    assert adv_replay == []

    app = create_app(ConsoleConfig())
    with TestClient(app) as client:
        # 1. Initial GET returns all 7 journeys in "unchecked" state at version 1
        initial = client.get("/api/v1/backplane/journeys/readiness")
        assert initial.status_code == 200
        journeys = initial.json()["journeys"]
        assert [j["journey"] for j in journeys] == list(ALL_JOURNEYS)
        assert all(j["state"] == "unchecked" for j in journeys)

        # 2. Evaluate paired_text (ready because default seating is paired) and desktop_text (blocked because seating is paired)
        paired_eval = client.post(
            "/api/v1/backplane/journeys/readiness",
            json={"journey": "paired_text", "expected_version": 1, "check_providers": True},
        )
        assert paired_eval.status_code == 200
        assert paired_eval.json()["state"] == "ready"

        solo_eval = client.post(
            "/api/v1/backplane/journeys/readiness",
            json={"journey": "desktop_text", "expected_version": 1, "check_providers": True},
        )
        assert solo_eval.status_code == 200
        assert solo_eval.json()["state"] == "blocked"

        # 3. Updating runtime profile to solo_chat_live increments version to 2 and marks cached paired_text stale
        upd = client.put(
            "/api/v1/backplane/runtime-profile",
            json={"expected_version": 1, "preset_id": "solo_chat_live"},
        )
        assert upd.status_code == 200
        assert upd.json()["version"] == 2

        cached_after = client.get(
            "/api/v1/backplane/journeys/readiness",
            params={"journey": "paired_text"},
        )
        assert cached_after.status_code == 200
        assert cached_after.json()["state"] == "stale"

        # 4. Evaluating desktop_text at version 2 is now ready
        solo_eval_v2 = client.post(
            "/api/v1/backplane/journeys/readiness",
            json={"journey": "desktop_text", "expected_version": 2, "check_providers": True},
        )
        assert solo_eval_v2.status_code == 200
        assert solo_eval_v2.json()["state"] == "ready"
