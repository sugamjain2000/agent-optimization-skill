"""End-to-end cross-stack HTTP contract tests across frontend, client, and gateway routes.

Exercises a composed ``create_app(...)`` FastAPI application via ``TestClient`` to
verify that every Wave 1 and Wave 2 browser ``fetch(...)`` path, header, query
parameter, and JSON payload matches the mounted gateway routes 1:1.
"""

from __future__ import annotations

from datetime import datetime
from http.cookies import SimpleCookie
from typing import Any, cast

from fastapi.testclient import TestClient

from companion_gateway.config import (
    ConsoleConfig,
    FeatureConfig,
    PairedRuntimeConfig,
    PresenterRuntimeConfig,
    ProviderConfig,
    ServerConfig,
)
from companion_gateway.events.models import (
    WorkflowStateEventPayload,
    WorkflowStatePayload,
    WorkflowStepPayload,
)
from companion_gateway.main import create_app
from companion_gateway.presenter.service import PresenterAdmissionPort
from companion_gateway.provider.dialogflow import (
    DialogflowClient,
    ProviderBinding,
    ProviderMessageSubmission,
    ProviderReactiveSubmission,
    deterministic_conversation_id,
)
from companion_gateway.runtime.composition import RuntimeSecrets
from companion_gateway.runtime.documents import InMemoryDocumentBackend

ORIGIN = "http://127.0.0.1:5173"
PROJECT = "cymbal-demo"
LOCATION = "us-central1"
PROFILE_ID = "cymbal-profile"


class _EdgeAdmitted(PresenterAdmissionPort):
    def require_admitted(self) -> None:
        return


class _HermeticProvider:
    conversation_profile_name = (
        f"projects/{PROJECT}/locations/{LOCATION}/conversationProfiles/{PROFILE_ID}"
    )

    @staticmethod
    def _binding(call_id: str) -> ProviderBinding:
        conv_id = deterministic_conversation_id(call_id)
        conversation = f"projects/{PROJECT}/locations/{LOCATION}/conversations/{conv_id}"
        return ProviderBinding(
            conversation_id=conv_id,
            conversation_name=conversation,
            agent_participant_id="agent-0001",
            agent_participant_name=f"{conversation}/participants/agent-0001",
            caller_participant_id="caller-0001",
            caller_participant_name=f"{conversation}/participants/caller-0001",
        )

    async def setup(self, call_id: str) -> ProviderBinding:
        return self._binding(call_id)

    async def reconcile_setup(self, call_id: str) -> ProviderBinding:
        return self._binding(call_id)

    async def send_human_message(
        self,
        participant_name: str,
        text: str,
        *,
        request_id: str,
        message_send_time: datetime,
        language_code: str = "en-US",
    ) -> ProviderMessageSubmission:
        del text, message_send_time, language_code
        conversation = participant_name.rsplit("/participants/", 1)[0]
        return ProviderMessageSubmission(
            provider_conversation_name=conversation,
            provider_message_name=f"{conversation}/messages/{request_id}",
        )

    async def reactive_query(
        self,
        participant_name: str,
        query: str,
        *,
        request_id: str,
        message_send_time: datetime,
        language_code: str = "en-US",
    ) -> ProviderReactiveSubmission:
        del query, message_send_time, language_code
        conversation = participant_name.rsplit("/participants/", 1)[0]
        return ProviderReactiveSubmission(
            provider_conversation_name=conversation,
            provider_message_name=f"{conversation}/messages/{request_id}",
        )

    async def complete_conversation(self, conversation_name: str) -> dict[str, Any]:
        return {"name": conversation_name}

    async def cleanup_orphan(self, call_id: str) -> bool:
        del call_id
        return True

    async def aclose(self) -> None:
        return


def _build_composed_app() -> Any:
    config = ConsoleConfig(
        server=ServerConfig(allowed_origin=ORIGIN),
        features=FeatureConfig(text=True, voice=True),
        provider=ProviderConfig(
            project=PROJECT,
            location=LOCATION,
            conversation_profile_id=PROFILE_ID,
        ),
        paired=PairedRuntimeConfig(
            enabled=True,
            tenant_slug="demo-tenant",
            room_slug="demo-room",
            runtime_revision=1,
            room_generation=1,
            cookie_mode="loopback",
        ),
        presenter=PresenterRuntimeConfig(enabled=True),
    )
    return create_app(
        config,
        runtime_secrets=RuntimeSecrets(session_signing_key=b"cross-stack-contract-secret-0001"),
        document_backend=InMemoryDocumentBackend(),
        presenter_admission=_EdgeAdmitted(),
        provider_client=cast(DialogflowClient, _HermeticProvider()),
    )


def _cookie_pair(response: Any) -> str:
    parsed = SimpleCookie()
    parsed.load(response.headers["set-cookie"])
    name, morsel = next(iter(parsed.items()))
    return f"{name}={morsel.value}"


def _join_paired(client: TestClient, *, role: str, controller_id: str) -> dict[str, str]:
    client.cookies.clear()
    primed = client.get("/api/v1/tenants/demo-tenant/public")
    assert primed.status_code == 200
    browser_cookie = _cookie_pair(primed)
    client.cookies.clear()
    joined = client.post(
        "/api/v1/sessions",
        headers={
            "Origin": ORIGIN,
            "Cookie": browser_cookie,
            "Idempotency-Key": f"join-{role}-{controller_id}",
        },
        json={
            "tenantSlug": "demo-tenant",
            "instanceSlug": "demo-room",
            "role": role,
            "controllerId": controller_id,
        },
    )
    assert joined.status_code == 201, joined.text
    session_cookie = _cookie_pair(joined)
    client.cookies.clear()
    return {
        "Origin": ORIGIN,
        "Cookie": session_cookie,
        "X-Pilot-Controller-ID": controller_id,
        "X-Pilot-Controller-Epoch": "1",
    }


def test_demo_package_translation_and_caller_turn_audio_cross_stack_contract() -> None:
    app = _build_composed_app()
    origin_headers = {"Origin": ORIGIN, "Sec-Fetch-Site": "same-origin"}

    with TestClient(app, base_url=ORIGIN) as client:
        # 1. GET /api/v1/demo -> deriveDemoCallerTurns contract
        demo_resp = client.get("/api/v1/demo")
        assert demo_resp.status_code == 200
        demo_data = demo_resp.json()
        assert isinstance(demo_data.get("callerBriefs"), list)
        assert isinstance(demo_data.get("examplePrompts"), list)
        if demo_data["callerBriefs"]:
            scenarios = demo_data["callerBriefs"][0].get("scenarios", [])
            assert isinstance(scenarios, list)
            if scenarios:
                assert "id" in scenarios[0]
                assert "opening" in scenarios[0]

        # 2. Presenter session + call bootstrap
        pres_headers = {
            **origin_headers,
            "X-Presenter-Controller-ID": "presenter-tab-contract",
        }
        assert client.get("/api/demo/presenter/browser", headers=pres_headers).status_code == 204
        session_resp = client.post("/api/demo/presenter/session", headers=pres_headers)
        assert session_resp.status_code == 201
        epoch = str(session_resp.json()["controllerEpoch"])
        call_headers = {**pres_headers, "X-Presenter-Controller-Epoch": epoch}

        call_resp = client.post(
            "/api/demo/presenter/calls",
            headers=call_headers,
            json={"modality": "chat", "idempotencyKey": "pres-chat-0001"},
        )
        assert call_resp.status_code == 201
        call_id = str(call_resp.json()["callId"])

        # 3. POST /api/v1/translation + GET /api/v1/translation?callId=... (useTranslationSync)
        tx_post = client.post(
            "/api/v1/translation",
            headers=origin_headers,
            json={"call_id": call_id, "enabled": True, "customer_language": "es-US"},
        )
        assert tx_post.status_code == 200, tx_post.text
        tx_body = tx_post.json()
        assert tx_body["callId"] == call_id
        assert tx_body["enabled"] is True
        assert tx_body["customerLanguage"] == "es-US"

        tx_get = client.get("/api/v1/translation", params={"callId": call_id})
        assert tx_get.status_code == 200
        assert tx_get.json()["enabled"] is True
        assert tx_get.json()["customerLanguage"] == "es-US"

        # 4. POST /api/v1/voice/caller-turn-audio (callerTurnPlayback.ts)
        #    When translation is enabled for call_id and language_code is omitted/en-US,
        #    caller-turn-audio automatically rotates TTS language to customerLanguage (es-US).
        tts_resp = client.post(
            "/api/v1/voice/caller-turn-audio",
            headers=call_headers,
            json={
                "session_id": call_id,
                "call_id": call_id,
                "text": "Mi tarjeta fue declinada en la farmacia.",
                "voice_name": "Kore",
                "controller_id": "presenter-tab-contract",
                "controller_epoch": int(epoch),
            },
        )
        assert tts_resp.status_code == 200, tts_resp.text
        tts_data = tts_resp.json()
        assert tts_data["ok"] is True
        assert tts_data["audio_wav_base64"]
        assert tts_data["audio_base64"]
        assert tts_data["duration_ms"] > 0
        assert tts_data["language_code"] == "es-US"


def test_presenter_and_paired_kit_workflow_actions_emit_sse_updates() -> None:
    app = _build_composed_app()
    origin_headers = {"Origin": ORIGIN, "Sec-Fetch-Site": "same-origin"}

    with TestClient(app, base_url=ORIGIN) as client:
        # Part A: Presenter /api/demo/presenter/kit/workflow (used by useLiveConsole -> WorkflowCard)
        pres_headers = {
            **origin_headers,
            "X-Presenter-Controller-ID": "presenter-wf-tab",
        }
        assert client.get("/api/demo/presenter/browser", headers=pres_headers).status_code == 204
        session_resp = client.post("/api/demo/presenter/session", headers=pres_headers)
        assert session_resp.status_code == 201
        call_headers = {
            **pres_headers,
            "X-Presenter-Controller-Epoch": str(session_resp.json()["controllerEpoch"]),
        }
        call_resp = client.post(
            "/api/demo/presenter/calls",
            headers=call_headers,
            json={"modality": "chat", "idempotencyKey": "pres-wf-call-0001"},
        )
        assert call_resp.status_code == 201
        pres_call_id = str(call_resp.json()["callId"])

        # Seed a live workflow event on the call's EventLog (simulating live Dialogflow/UIM emission)
        app.state.runtime.event_log_factory(pres_call_id).append(
            "workflow.update",
            WorkflowStateEventPayload(
                workflow=WorkflowStatePayload(
                    workflow_id="wf_live_verification",
                    workflow_display_name="Member Card Verification",
                    execution_state="RUNNING",
                    active_step_id="step_verify",
                    steps=[
                        WorkflowStepPayload(
                            step_id="step_verify",
                            step_title="Verify member ZIP and DOB",
                            state="ACTIVE",
                            required_variables=["member_zip"],
                        ),
                        WorkflowStepPayload(
                            step_id="step_reissue",
                            step_title="Issue expedited card replacement",
                            state="NOT_STARTED",
                        ),
                    ],
                )
            ),
            visible_to=frozenset({"agent"}),
        )

        # Save required variable via exact HeadlessCompanionClient camelCase wire payload
        edit_vars = client.post(
            "/api/demo/presenter/kit/workflow",
            headers=call_headers,
            json={
                "conversation": pres_call_id,
                "action": "edit_variables",
                "workflowId": "wf_live_verification",
                "stepId": "step_verify",
                "variables": {"member_zip": "94105"},
            },
        )
        assert edit_vars.status_code == 200, edit_vars.text
        assert edit_vars.json()["state"] == "completed"

        # Complete step_verify -> advances to step_reissue
        complete_step = client.post(
            "/api/demo/presenter/kit/workflow",
            headers=call_headers,
            json={
                "conversation": pres_call_id,
                "action": "complete_step",
                "workflowId": "wf_live_verification",
                "stepId": "step_verify",
            },
        )
        assert complete_step.status_code == 200, complete_step.text

        events_resp = client.get(
            f"/api/demo/presenter/calls/{pres_call_id}/events",
            params={"afterSequence": 0, "limit": 50},
            headers=call_headers,
        )
        assert events_resp.status_code == 200
        wf_events = [
            ev for ev in events_resp.json()["events"] if ev["kind"] == "workflow.update"
        ]
        assert len(wf_events) >= 3
        latest_wf = wf_events[-1]["payload"]["workflow"]
        assert latest_wf["activeStepId"] == "step_reissue"
        assert latest_wf["steps"][0]["state"] == "DONE"
        assert latest_wf["steps"][0]["collectedVariables"] == {"member_zip": "94105"}

        # End presenter call so paired call can claim the room cleanly
        end_resp = client.post(
            f"/api/demo/presenter/calls/{pres_call_id}/end",
            headers=call_headers,
            json={"idempotencyKey": "pres-wf-end-0001"},
        )
        assert end_resp.status_code == 200

        # Part B: Paired /api/v1/kit/workflow (used by usePairedConversation -> WorkflowCard)
        caller_headers = _join_paired(client, role="caller", controller_id="paired-caller-wf")
        agent_headers = _join_paired(client, role="agent", controller_id="paired-agent-wf")

        assert (
            client.put(
                "/api/v1/agent/presence",
                headers=agent_headers,
                json={"state": "available", "idempotencyKey": "paired-pres-0001"},
            ).status_code
            == 200
        )
        offered = client.post(
            "/api/v1/calls",
            headers=caller_headers,
            json={"modality": "chat", "idempotencyKey": "paired-offer-0001"},
        )
        assert offered.status_code == 201
        paired_call_id = str(offered.json()["callId"])
        accepted = client.post(
            f"/api/v1/calls/{paired_call_id}/accept",
            headers=agent_headers,
            json={"idempotencyKey": "paired-accept-0001"},
        )
        assert accepted.status_code == 200

        # Start built-in cue workflow wf_claim_docs via /api/v1/kit/workflow
        paired_wf = client.post(
            "/api/v1/kit/workflow",
            headers=agent_headers,
            json={
                "conversation": paired_call_id,
                "action": "complete_step",
                "workflowId": "wf_claim_docs",
                "stepId": "cs_1",
            },
        )
        assert paired_wf.status_code == 200, paired_wf.text
        assert paired_wf.json()["state"] == "completed"

        paired_events = client.get(
            f"/api/v1/calls/{paired_call_id}/events",
            params={"afterSequence": 0, "limit": 50},
            headers=agent_headers,
        )
        assert paired_events.status_code == 200
        paired_wf_events = [
            ev for ev in paired_events.json()["events"] if ev["kind"] == "workflow.update"
        ]
        assert len(paired_wf_events) >= 1
        assert paired_wf_events[-1]["payload"]["workflow"]["workflowId"] == "wf_claim_docs"
        assert paired_wf_events[-1]["payload"]["workflow"]["activeStepId"] == "cs_2"


def test_handoff_aliases_agent_seat_and_backplane_same_project_contracts() -> None:
    app = _build_composed_app()
    origin_headers = {"Origin": ORIGIN}

    with TestClient(app, base_url=ORIGIN) as client:
        # 1. Handoff enqueue via /api/v1/handoff + list via /api/v1/handoffs + claim via /api/v1/backplane/handoff
        enqueued = client.post(
            "/api/v1/handoff",
            headers=origin_headers,
            json={
                "source": "live",
                "origin": "va",
                "reason": "Member requests HSA card dispute specialist",
                "summary": "Verified member Dana Rivera; $245 dental claim hold.",
                "customerName": "Dana Rivera",
                "verified": True,
            },
        )
        assert enqueued.status_code == 200, enqueued.text
        handoff_id = str(enqueued.json()["handoff"]["id"])

        listed_plural = client.get("/api/v1/handoffs")
        assert listed_plural.status_code == 200
        assert any(h["id"] == handoff_id for h in listed_plural.json()["handoffs"])

        claimed = client.post(
            f"/api/v1/backplane/handoff/{handoff_id}/claim",
            headers=origin_headers,
            json={"callId": "call-handoff-claim-1", "seedWarmHandoff": False},
        )
        assert claimed.status_code == 200, claimed.text
        assert claimed.json()["handoff"]["status"] == "claimed"

        ended = client.post(
            "/api/v1/handoff/end_session",
            headers=origin_headers,
            json={"handoffId": handoff_id, "callId": "call-handoff-claim-1"},
        )
        assert ended.status_code == 200

        # 2. Agent Seat lock: camelCase claim -> 409 conflict -> force=True takeover -> release
        seat_1 = client.post(
            "/api/v1/agent-seat",
            headers=origin_headers,
            json={"tabId": "agent-tab-alpha", "operatorId": "op-1"},
        )
        assert seat_1.status_code == 200
        assert seat_1.json()["occupied"] is True
        assert seat_1.json()["tabId"] == "agent-tab-alpha"

        conflict = client.post(
            "/api/v1/agent-seat",
            headers=origin_headers,
            json={"tabId": "agent-tab-beta", "operatorId": "op-2"},
        )
        assert conflict.status_code == 409
        assert conflict.json()["error"]["code"] == "AGENT_SEAT_OCCUPIED"

        takeover = client.post(
            "/api/v1/agent-seat",
            headers=origin_headers,
            json={"tabId": "agent-tab-beta", "operatorId": "op-2", "force": True},
        )
        assert takeover.status_code == 200
        assert takeover.json()["tabId"] == "agent-tab-beta"
        assert takeover.json()["epoch"] >= 2

        released = client.post(
            "/api/v1/agent-seat/release",
            headers=origin_headers,
            json={"tabId": "agent-tab-beta", "operatorId": "op-2"},
        )
        assert released.status_code == 200
        assert released.json()["occupied"] is False

        # 3. Backplane endpoints & Same-Project 422 guard
        presets = client.get("/api/v1/backplane/presets")
        assert presets.status_code == 200
        assert "presets" in presets.json()

        prof_get = client.get("/api/v1/backplane/runtime-profile")
        assert prof_get.status_code == 200
        ver = int(prof_get.json()["version"])

        bad_proj = client.put(
            "/api/v1/backplane/runtime-profile",
            headers=origin_headers,
            json={
                "expected_version": ver,
                "companion_agent_name": "projects/cymbal-alpha/locations/us/apps/app-1",
                "conversation_profile": "projects/cymbal-beta/locations/us/conversationProfiles/prof-1",
            },
        )
        assert bad_proj.status_code == 422
        assert bad_proj.json()["code"] == "SAME_PROJECT_REQUIRED"

        binding = client.post(
            "/api/v1/backplane/companion-binding/resolve",
            headers=origin_headers,
            json={
                "companion_agent_name": "projects/cymbal-alpha/locations/us/apps/app-1",
                "conversation_profile": "projects/cymbal-alpha/locations/us/conversationProfiles/prof-1",
            },
        )
        assert binding.status_code == 200

        readiness = client.post(
            "/api/v1/backplane/readiness",
            headers=origin_headers,
            json={
                "companion_agent_name": "projects/cymbal-alpha/locations/us/apps/app-1",
                "conversation_profile": "projects/cymbal-alpha/locations/us/conversationProfiles/prof-1",
            },
        )
        assert readiness.status_code == 200

        journeys = client.get("/api/v1/backplane/journeys/readiness")
        assert journeys.status_code == 200
        assert "journeys" in journeys.json()
