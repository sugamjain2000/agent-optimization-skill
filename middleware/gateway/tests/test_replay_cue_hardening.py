"""Regression tests for Replay, Live Cue, Guided Workflow wire hardening, and Demo Linter."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.testclient import TestClient

from companion_gateway.cues.models import (
    CueBundle,
    CueEmitItem,
    CueMatchRule,
    CueRule,
    UpdateCueServiceStateRequest,
)
from companion_gateway.cues.service import LiveCueService
from companion_gateway.cues.workflow_wire import (
    beat_guidance_payload,
    build_wire_workflow_state,
    compile_replay_beats,
    effective_cue_replies,
    normalize_cue_item,
)
from companion_gateway.main import create_app
from companion_gateway.runtime.store import EventLog, InMemoryEventRepository
from companion_gateway.uim.sanitize import prepare_uim_relay_data

ROOT = Path(__file__).resolve().parents[3]
CONV = "projects/cymbal-demo/locations/us/conversations/conv-900"


def _load_linter() -> Any:
    linter_path = ROOT / "repo-tooling/checks/lint_demo_build.py"
    spec = importlib.util.spec_from_file_location("lint_demo_build", linter_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["lint_demo_build"] = module
    spec.loader.exec_module(module)
    return module


def test_rca_trap_1_and_2_spoken_workflow_replies_and_agent_dedup() -> None:
    beats = [
        {
            "label": "1. Caller reports stolen card",
            "utterance": "Someone stole my debit card ending in 4471.",
            "speaker": "caller",
            "workflow_state": {
                "workflow_id": "card-replacement",
                "display_name": "Replace Card",
                "execution_state": "RUNNING",
                "steps": [
                    {
                        "id": "verify_addr",
                        "title": "Confirm address",
                        "step_type": "INFORMATION_COLLECTION",
                        "state": "ACTIVE",
                        "instruction": "Confirm shipping address on file.",
                        "suggested_reply": "I have locked card 4471. Should we ship the new card to 88 Riverside Ave?",
                        "verbatim": True,
                    }
                ],
            },
        },
        {
            "label": "2. Caller confirms address before explicit agent turn",
            "utterance": "Yes, 88 Riverside Ave please.",
            "speaker": "caller",
            "smart_replies": ["Fallback reply that should be suppressed by beat 3"],
        },
        {
            "label": "3. Explicit agent confirmation",
            "utterance": "Great, submitting your expedited card replacement now.",
            "speaker": "agent",
        },
    ]
    assert effective_cue_replies(beats[0]) == [
        "I have locked card 4471. Should we ship the new card to 88 Riverside Ave?"
    ]
    steps = compile_replay_beats(beats, CONV)
    transcripts = [s["transcript"] for s in steps if "transcript" in s]
    # Beat 1 synthesizes human_agent reply from workflow step; Beat 2 suppresses synthesis because Beat 3 is explicit agent!
    assert transcripts == [
        {"role": "end_user", "text": "Someone stole my debit card ending in 4471."},
        {
            "role": "human_agent",
            "text": "I have locked card 4471. Should we ship the new card to 88 Riverside Ave?",
        },
        {"role": "end_user", "text": "Yes, 88 Riverside Ave please."},
        {"role": "human_agent", "text": "Great, submitting your expedited card replacement now."},
    ]


def test_rca_trap_3_normalize_cue_preserves_tools_and_dict_coaching_and_avoids_blank_card() -> None:
    raw_cue = {
        "cue_id": "cue_reissue",
        "label": "Reissue Card Gate",
        "any_of": [r"ship.*riverside", r"expedited"],
        "agent_coaching": {
            "title": "Approve Replacement Order",
            "suggested_action": "Review shipping speed and confirm card reissue.",
            "suggested_reply": "I am submitting the replacement order now.",
        },
        "tool_call": {
            "action": "reissue_card",
            "tool_display_name": "Reissue Visa Card",
            "state": "NEEDS_CONFIRMATION",
            "parameters": {"card_last4": "4471"},
        },
    }
    norm = normalize_cue_item(raw_cue)
    assert norm["tool_call"]["action"] == "reissue_card"
    assert isinstance(norm["agent_coaching"], dict)
    assert norm["smart_replies"] == ["I am submitting the replacement order now."]

    # Tool-only completion beat must emit guidances=[] (no blank "Coaching" card!)
    tool_done_env = beat_guidance_payload(
        {
            "label": "Tool Completed",
            "tool_call": {
                "action": "reissue_card",
                "state": "COMPLETED",
                "result": {"order_id": "CRD-8839"},
            },
        },
        CONV,
    )
    cs = tool_done_env["suggestionResults"][0]["generateCompanionSuggestionsResponse"][
        "companionSuggestion"
    ]
    assert cs["guidances"] == []
    assert cs["toolCalls"][0]["toolCallResult"]["action"] == "reissue_card"


def test_rca_trap_4_system_action_end_workflow_and_completed_split_survive_uim_sanitizer() -> None:
    wire_wf = build_wire_workflow_state(
        {
            "workflow_id": "card-replacement",
            "display_name": "Replace Card",
            "execution_state": "RUNNING",
            "steps": [
                {
                    "id": "lookup",
                    "title": "Lookup Profile",
                    "step_type": "SYSTEM_ACTION",
                    "state": "ACTIVE",
                    "tool_name": "projects/cymbal-demo/locations/us-central1/apps/bank/tools/lookup_profile",
                    "instruction": "Fetch account profile.",
                },
                {
                    "id": "done",
                    "title": "Complete",
                    "step_type": "END_WORKFLOW",
                    "state": "NOT_STARTED",
                },
            ],
        },
        CONV,
    )
    assert "messageSuggestionConfig" not in wire_wf["steps"][0]["actions"][0]["action"]["systemAction"]
    assert "actions" not in wire_wf["steps"][1]

    completed_env = beat_guidance_payload(
        {
            "title": "Card Replacement Complete",
            "agent_coaching": {
                "title": "Closing Disclosure",
                "suggested_action": "Provide confirmation CRD-8839.",
                "suggested_reply": "Your replacement card CRD-8839 will arrive in 2 business days.",
            },
            "workflow_state": {
                "workflow_id": "card-replacement",
                "display_name": "Replace Card",
                "execution_state": "COMPLETED",
                "steps": [
                    {"id": "lookup", "title": "Lookup Profile", "state": "DONE"},
                    {"id": "done", "title": "Complete", "step_type": "END_WORKFLOW", "state": "DONE"},
                ],
            },
        },
        CONV,
    )
    relayed = json.loads(prepare_uim_relay_data(json.dumps(completed_env)))
    guidances = relayed["suggestionResults"][0]["generateCompanionSuggestionsResponse"][
        "companionSuggestion"
    ]["guidances"]
    assert len(guidances) == 2
    assert guidances[0]["workflowState"]["state"] == "COMPLETED"
    assert (
        guidances[1]["suggestedReply"]
        == "Your replacement card CRD-8839 will arrive in 2 business days."
    )


@pytest.mark.asyncio
async def test_rca_trap_5_live_cue_service_emits_real_uim_workflow_state_and_persists_across_cues() -> None:
    logs: dict[str, EventLog] = {}

    def log_factory(cid: str) -> EventLog:
        if cid not in logs:
            logs[cid] = EventLog(cid, repository=InMemoryEventRepository(cid))
        return logs[cid]

    relayed_envelopes: list[dict[str, Any]] = []
    mock_notifier = MagicMock()

    async def capture_relay(
        data_type: str,
        *,
        conversation: str,
        data: str,
        publish_time: str,
        message_id: str,
    ) -> None:
        relayed_envelopes.append(json.loads(data))

    mock_notifier.relay = AsyncMock(side_effect=capture_relay)
    mock_notifier._loop = None

    bundle = CueBundle(
        bundle_id="wf-hardening",
        display_name="Workflow Hardening Cartridge",
        description="Tests real UIM workflowState emission and cross-cue persistence.",
        rules=[
            CueRule(
                id="cue_open_wf",
                label="1. Open Workflow",
                match=CueMatchRule(any_of=(r"blocked card", r"compromised"), speaker="caller"),
                emit=[
                    CueEmitItem(
                        kind="workflow.update",
                        payload={
                            "workflow_id": "cymbal-card-replace",
                            "workflow_display_name": "Card Replacement SOP",
                            "execution_state": "RUNNING",
                            "steps": [
                                {
                                    "step_id": "s1",
                                    "title": "Confirm address",
                                    "step_type": "INFORMATION_COLLECTION",
                                    "state": "ACTIVE",
                                    "required_variables": ["city"],
                                    "suggested_reply": "Please confirm your city.",
                                },
                                {
                                    "step_id": "s2",
                                    "title": "Finish",
                                    "step_type": "END_WORKFLOW",
                                    "state": "NOT_STARTED",
                                },
                            ],
                        },
                    )
                ],
            ),
            CueRule(
                id="cue_mid_guidance",
                label="2. Mid-Call Policy Tip",
                match=CueMatchRule(word="expedited", speaker="caller", after_rule_id="cue_open_wf"),
                emit=[
                    CueEmitItem(
                        kind="guidance.upsert",
                        payload={
                            "title": "Expedited Fee Waiver",
                            "suggested_action": "Waive the $15 expedited courier fee for compromised cards.",
                        },
                    )
                ],
            ),
        ],
    )

    service = LiveCueService(
        event_log_factory=log_factory,
        uim_notifier=mock_notifier,
        uim_binding_lookup=lambda: CONV,
        bundles={"wf-hardening": bundle},
        default_bundle="wf-hardening",
    )
    service.update_state(UpdateCueServiceStateRequest(enabled=True))

    # Fire cue 1 via multi-phrase regex any_of
    fired_1 = service.on_transcript(
        conversation_id="c-1",
        speaker="caller",
        text="I have a blocked card that needs replacing.",
    )
    assert fired_1 == ["cue_open_wf"]
    import asyncio

    await asyncio.sleep(0)
    assert relayed_envelopes, "UIM relay must fire for workflow.update"
    wf_g = relayed_envelopes[-1]["suggestionResults"][0][
        "generateCompanionSuggestionsResponse"
    ]["companionSuggestion"]["guidances"][0]
    assert wf_g["workflowState"]["state"] == "RUNNING"
    assert wf_g["suggestedWorkflows"][0]["displayName"] == "Card Replacement SOP"

    # Interactive variable edit via apply_workflow_action
    service.apply_workflow_action(
        "c-1",
        {"action": "edit_variables", "step_id": "s1", "variables": {"city": "Seattle"}},
    )
    await asyncio.sleep(0)

    # Fire intermediate non-workflow cue -> active RUNNING workflow + edited variable stay mounted!
    fired_2 = service.on_transcript(
        conversation_id="c-1",
        speaker="caller",
        text="Can I get expedited delivery?",
    )
    assert fired_2 == ["cue_mid_guidance"]
    await asyncio.sleep(0)
    mid_guidances = relayed_envelopes[-1]["suggestionResults"][0][
        "generateCompanionSuggestionsResponse"
    ]["companionSuggestion"]["guidances"]
    assert any(g.get("workflowState", {}).get("state") == "RUNNING" for g in mid_guidances)
    persisted_wf = next(g["workflowState"] for g in mid_guidances if g.get("workflowState"))
    assert persisted_wf["stepVariables"][0]["variables"][0]["value"] == "Seattle"


def test_cues_http_workflow_action_and_local_analyze_content_routes() -> None:
    app = create_app()
    client = TestClient(app)
    client.put("/api/v1/cues/state", json={"enabled": True, "activeBundleId": "optum-voice-pilot"})
    client.post("/api/v1/cues/trigger/cue_decline_walgreens?callId=call-wf-1")

    # Complete step ws_1 over HTTP /api/v1/cues/workflow-action
    res = client.post(
        "/api/v1/cues/workflow-action?callId=call-wf-1",
        json={
            "action": "complete_step",
            "stepId": "ws_1",
            "variables": {"purchase_amount": "$84.50"},
        },
    )
    assert res.status_code == 200
    assert res.json()["workflowState"]["steps"][0]["state"] == "DONE"
    assert res.json()["workflowState"]["steps"][1]["state"] == "ACTIVE"

    # Local tool confirmation over /api/v1/cues/analyze-content
    tool_res = client.post(
        "/api/v1/cues/analyze-content?callId=call-wf-1",
        json={
            "suggestionInput": {
                "answerRecord": f"{CONV}/answerRecords/local-tool-place_temp_hold_override",
                "action": "CONFIRM",
                "parameters": {"amount": "48.50"},
            }
        },
    )
    assert tool_res.status_code == 200
    cs = tool_res.json()["humanAgentSuggestionResults"][0][
        "generateCompanionSuggestionsResponse"
    ]["companionSuggestion"]
    assert cs["toolCalls"][0]["toolCallResult"]["action"] == "place_temp_hold_override"


def test_lint_demo_build_rules_and_clean_repo_tree() -> None:
    linter = _load_linter()

    # Repo demo-build/ and builtin cue bundles must have 0 error-severity issues
    repo_issues = linter.lint_demo_build_tree(ROOT)
    assert [i for i in repo_issues if i.severity == "error"] == []

    # Exercise error and warning codes on synthetic malformed config
    bad_cfg = {
        "companionWorkflows": [
            {
                "name": "projects/cymbal-demo/locations/global/companionAgentWorkflows/wf-broken",
                "displayName": "Broken Graph Workflow",
                "startStepId": "s1",
                "steps": [
                    {
                        "id": "s1",
                        "stepType": "SYSTEM_ACTION",
                        "messageSuggestionConfig": {"content": "illegal"},
                        "branches": [{"targetStepId": "missing_step"}],
                    },
                    {
                        "id": "orphan",
                        "stepType": "INFORMATION_COLLECTION",
                        "branches": [],
                    },
                ],
            },
            {
                "name": "projects/cymbal-demo/locations/global/companionAgentWorkflows/wf-confirm",
                "displayName": "Confirm Required Workflow",
                "workflowTriggerConfig": {"triggerInstruction": "Trigger on reissue."},
                "steps": [
                    {
                        "id": "s_sys",
                        "stepType": "SYSTEM_ACTION",
                        "systemActionConfig": {
                            "cesTool": "projects/cymbal-demo/locations/us-central1/apps/a/tools/t",
                            "confirmationRequirement": "REQUIRED",
                        },
                    },
                    {"id": "s_end", "stepType": "END_WORKFLOW"},
                ],
            },
        ],
        "companionAgent": {"workflowIds": ["wf-confirm", "wf-dangling"]},
        "cues": [
            {
                "cue_id": "c1",
                "word": "hi",
                "workflow_state": {
                    "workflow_id": "wf-confirm",
                    "execution_state": "RUNNING",
                    "steps": [{"id": "s_sys", "state": "ACTIVE"}],
                },
            },
            {
                "cue_id": "c_interrupt",
                "any_of": ["[unclosed"],
                "agent_coaching": "Call lookup_customer_profile tool now.",
            },
            {
                "cue_id": "c1",
                "word": "confirmword",
                "after_rule_id": "nonexistent_rule",
                "workflow_state": {
                    "workflow_id": "wf-confirm",
                    "execution_state": "COMPLETED",
                    "steps": [
                        {"id": "s_sys", "state": "DONE"},
                        {"id": "s_end", "step_type": "END_WORKFLOW", "state": "DONE"},
                    ],
                },
            },
        ],
        "beats": [
            {
                "utterance": "First caller turn",
                "speaker": "caller",
                "guidance": {"title": "Same Title"},
                "workflow_state": {
                    "workflow_id": "wf-confirm",
                    "execution_state": "RUNNING",
                    "steps": [{"id": "s_sys", "step_type": "INFORMATIONAL_MESSAGE", "state": "ACTIVE"}],
                },
                "tool": {"ref": "gate-1", "name": "reissue", "state": "needs-confirmation"},
            },
            {
                "utterance": "Second caller turn without agent reply",
                "speaker": "caller",
                "guidance": {"title": "Same Title"},
            },
        ],
    }
    issues = linter.lint_aa_config(bad_cfg)
    codes = {i.code for i in issues}
    for expected in (
        "LINT-E003",
        "LINT-E004",
        "LINT-E008",
        "LINT-W005",
        "LINT-W007",
        "LINT-W009",
        "LINT-W010",
        "LINT-W011",
        "LINT-W013",
        "LINT-W014",
        "LINT-W015",
        "LINT-W016",
    ):
        assert expected in codes, f"Missing expected lint code {expected} in {sorted(codes)}"

    w012_issues = linter.lint_aa_config(
        {
            "companionWorkflows": [bad_cfg["companionWorkflows"][1]],
            "cues": [{"cue_id": "c_only", "word": "reissue", "agent_coaching": "Verify identity."}],
        }
    )
    assert "LINT-W012" in {i.code for i in w012_issues}

    assert linter.validate_cues([], path_prefix="empty")[0].code == "LINT-W003"
    assert linter.validate_cues([{"cue_id": "empty_surface", "word": "walgreens"}])[0].code == "LINT-W004"
    assert linter.validate_replay_beats([])[0].code == "LINT-E005"
    assert (
        linter.validate_replay_beats([{"caller": "Hello?", "agent": "Hi!"}])[0].code == "LINT-W006"
    )
