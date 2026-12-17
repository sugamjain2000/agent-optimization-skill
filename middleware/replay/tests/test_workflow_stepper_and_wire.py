"""Tests for interactive workflow stepper, wire builders, and replay shape invariants."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from companion_replay.contract import load_contract
from companion_replay.evidence import load_catalog
from companion_replay.models import ClickThru, WorkflowDefinition
from companion_replay.package import ReplayConfig
from companion_replay.uim_runtime.player import ReplayPlayer
from companion_replay.uim_runtime.runtime import replay_conversation_name
from companion_replay.uim_runtime.tape import compile_tape
from companion_replay.uim_runtime.workflow_state import (
    WorkflowTransitionError,
    merge_persisted_workflow,
    reduce_replay_workflow_action,
)
from companion_replay.uim_runtime.workflow_wire import (
    beat_guidance_payload,
    build_wire_workflow_state,
    compile_replay_beats,
    effective_cue_replies,
)

ROOT = Path(__file__).resolve().parents[3]
PACK = ROOT / "middleware/replay/tests/fixtures/cymbal-compatibility"
CONV = "projects/cymbal-demo/locations/us/conversations/conv-test"


class _Sink:
    def __init__(self) -> None:
        self.relays: list[tuple[str, str, str]] = []

    async def relay(
        self,
        data_type: str,
        *,
        conversation: str,
        data: str,
        publish_time: str | None,
        message_id: str,
    ) -> None:
        self.relays.append((data_type, data, message_id))

    def restore_lifecycle(
        self,
        *,
        conversation: str,
        data: str | None,
        publish_time: str | None = None,
        message_id: str,
    ) -> None:
        return None

    async def wait_for_join(
        self, conversation: str, *, after: float, timeout: float = 20.0
    ) -> bool:
        return True


def _sample_wire_wf() -> dict[str, Any]:
    return build_wire_workflow_state(
        {
            "workflow_id": "card-replacement",
            "display_name": "Card Replacement SOP",
            "execution_state": "RUNNING",
            "execution_id": 1,
            "steps": [
                {
                    "id": "verify_address",
                    "title": "Verify shipping address",
                    "step_type": "INFORMATION_COLLECTION",
                    "state": "ACTIVE",
                    "instruction": "Confirm shipping city and zip code.",
                    "required_variables": ["shipping_city"],
                    "suggested_reply": "Can you confirm your shipping city?",
                },
                {
                    "id": "reissue_card",
                    "title": "Reissue debit card",
                    "step_type": "SYSTEM_ACTION",
                    "state": "NOT_STARTED",
                    "tool_name": "projects/cymbal-demo/locations/us-central1/apps/bank/tools/reissue_card",
                    "confirmation_required": True,
                    "instruction": "Submit replacement order.",
                },
                {
                    "id": "finish",
                    "title": "Wrap up replacement",
                    "step_type": "END_WORKFLOW",
                    "state": "NOT_STARTED",
                },
            ],
        },
        CONV,
    )


def test_wire_workflow_system_action_and_end_workflow_proto_invariants() -> None:
    wire = _sample_wire_wf()
    step_collect, step_sys, step_end = wire["steps"]

    collect_body = step_collect["actions"][0]["action"]["humanAgentAction"][
        "informationCollectionAction"
    ]
    assert collect_body["variables"] == [{"name": "shipping_city", "stringType": {}}]
    assert collect_body["messageSuggestionConfig"] == {
        "content": "Can you confirm your shipping city?",
        "verbatim": False,
    }

    sys_action = step_sys["actions"][0]["action"]["systemAction"]
    assert sys_action["cesToolSpec"]["confirmationRequirement"] == "REQUIRED"
    assert "messageSuggestionConfig" not in sys_action

    # END_WORKFLOW must never carry actions on the UIM protobuf wire
    assert step_end["details"]["type"] == "END_WORKFLOW"
    assert "actions" not in step_end


def test_completed_workflow_splits_closing_guidance_into_second_entry() -> None:
    envelope = beat_guidance_payload(
        {
            "title": "Order Confirmed",
            "agent_coaching": {
                "title": "Replacement Complete",
                "suggested_action": "Share reference CRD-1002 with the caller.",
                "suggested_reply": "Your replacement card order CRD-1002 is confirmed.",
            },
            "workflow_state": {
                "workflow_id": "card-replacement",
                "display_name": "Card Replacement SOP",
                "execution_state": "COMPLETED",
                "steps": [
                    {"id": "verify_address", "title": "Verify address", "state": "DONE"},
                    {
                        "id": "finish",
                        "title": "Wrap up",
                        "step_type": "END_WORKFLOW",
                        "state": "DONE",
                    },
                ],
            },
        },
        CONV,
    )
    guidances = envelope["suggestionResults"][0]["generateCompanionSuggestionsResponse"][
        "companionSuggestion"
    ]["guidances"]
    assert len(guidances) == 2
    wf_card, closing_card = guidances
    assert wf_card["workflowState"]["state"] == "COMPLETED"
    assert "suggestedReply" not in wf_card
    assert closing_card["suggestedAction"] == "Share reference CRD-1002 with the caller."
    assert closing_card["suggestedReply"] == "Your replacement card order CRD-1002 is confirmed."


def test_verbatim_boolean_never_synthesizes_true_as_reply() -> None:
    cue = {
        "utterance": "My card was lost yesterday.",
        "speaker": "caller",
        "workflow_state": {
            "workflow_id": "card-replacement",
            "execution_state": "RUNNING",
            "steps": [
                {
                    "id": "s1",
                    "title": "Verify identity",
                    "state": "ACTIVE",
                    "instruction": "Verify caller identity.",
                    "verbatim": True,
                }
            ],
        },
    }
    assert effective_cue_replies(cue) == []
    compiled = compile_replay_beats([cue], CONV)
    transcripts = [s["transcript"] for s in compiled if "transcript" in s]
    assert len(transcripts) == 1
    assert transcripts[0]["role"] == "end_user"


def test_interactive_workflow_reducer_lifecycle_and_variable_merge() -> None:
    session: dict[str, Any] = {"workflow_state": _sample_wire_wf()}

    # Edit variable on active step 1 and complete step 1 -> step 2 becomes ACTIVE
    wf = reduce_replay_workflow_action(
        session,
        {
            "action": "complete_step",
            "step_id": "verify_address",
            "variables": {"shipping_city": "Austin"},
        },
    )
    assert wf["steps"][0]["state"] == "DONE"
    assert wf["steps"][1]["state"] == "ACTIVE"
    assert wf["stepVariables"] == [
        {"stepId": "verify_address", "variables": [{"variable": {"name": "shipping_city"}, "value": "Austin"}]}
    ]

    # Completing step 2 advances onto END_WORKFLOW, auto-completing the workflow!
    wf = reduce_replay_workflow_action(
        session, {"action": "complete_step", "step_id": "reissue_card"}
    )
    assert wf["steps"][2]["state"] == "DONE"
    assert wf["state"] == "COMPLETED"

    # Reverting step 2 re-opens the workflow to RUNNING
    wf = reduce_replay_workflow_action(
        session, {"action": "revert_step", "step_id": "reissue_card"}
    )
    assert wf["state"] == "RUNNING"
    assert wf["steps"][1]["state"] == "ACTIVE"
    assert wf["steps"][2]["state"] == "NOT_STARTED"

    # Restart after exit bumps executionId and clears variables
    reduce_replay_workflow_action(session, {"action": "exit_workflow"})
    assert session["workflow_state"]["state"] == "MANUALLY_EXITED"
    restarted = reduce_replay_workflow_action(session, {"action": "start_workflow"})
    assert restarted["executionId"] == 2
    assert restarted["stepVariables"] == []

    # Merge persisted variables across cues of same workflow/executionId
    prev = _sample_wire_wf()
    reduce_replay_workflow_action(
        {"workflow_state": prev},
        {"action": "edit_variables", "step_id": "verify_address", "variables": {"shipping_city": "Dallas"}},
    )
    # Re-create with edited variable
    edited = reduce_replay_workflow_action(
        {"workflow_state": _sample_wire_wf()},
        {"action": "edit_variables", "step_id": "verify_address", "variables": {"shipping_city": "Dallas"}},
    )
    incoming = _sample_wire_wf()
    incoming["steps"][0]["state"] = "DONE"
    incoming["steps"][1]["state"] = "ACTIVE"
    merged = merge_persisted_workflow(edited, incoming)
    assert merged["stepVariables"][0]["variables"][0]["value"] == "Dallas"


@pytest.mark.asyncio
async def test_player_and_proxy_interactive_workflow_and_local_tool_confirm() -> None:
    from fastapi import FastAPI

    from companion_replay.package import library_from_artifacts, load_selected_pack
    from companion_replay.uim_runtime.proxy import build_proxy_router
    from companion_replay.uim_runtime.runtime import (
        ReplayUimRuntime,
        build_control_router,
        build_token_router,
    )

    cfg = ReplayConfig(
        pack=PACK,
        contract_root=ROOT / "middleware/gateway/src",
        catalog=ROOT / "middleware/replay/recording-shapes/catalog.json",
    )
    artifact = load_selected_pack(cfg)
    library = library_from_artifacts((artifact,), artifact)
    runtime = ReplayUimRuntime(lambda: library, secret="replay-uim-notifier-secret-32chars!!")
    app = FastAPI()
    app.include_router(build_token_router(runtime))
    app.include_router(build_proxy_router(runtime))
    app.include_router(build_control_router(runtime), prefix="/api/replay")

    with TestClient(app) as client:
        tok = client.post("/api/v1/uim/notifier-token", json={}).json()
        headers = {"Authorization": f"Bearer {tok['token']}"}
        conversation = replay_conversation_name("replay-cymbal-compatibility")
        base = f"/api/v1/uim/df/v2beta1/{conversation}"

        # Seek past the first workflow step delivery
        client.post("/api/replay/uim/seek", json={"step": 8})

        # Complete active step via control route
        res = client.post("/api/replay/uim/workflow-action", json={"action": "complete_step"})
        assert res.status_code == 200
        wf_card = res.json()["humanAgentSuggestionResults"][0][
            "generateCompanionSuggestionsResponse"
        ]["companionSuggestion"]["guidances"][0]
        assert wf_card["workflowState"]["steps"][0]["state"] == "DONE"

        # Invalid override returns 409
        bad = client.post(
            f"{base}/participants/agent:analyzeContent",
            headers=headers,
            json={"action": "unsupported_op"},
        )
        assert bad.status_code == 409

        # Local /answerRecords/local-tool-* confirmation resolves synchronously
        local_rec = f"{conversation}/answerRecords/local-tool-reissue_card"
        confirm_res = client.post(
            f"{base}/participants/agent:analyzeContent",
            headers=headers,
            json={
                "suggestionInput": {
                    "answerRecord": local_rec,
                    "action": "CONFIRM",
                    "parameters": {"card_ending": "4471"},
                }
            },
        )
        assert confirm_res.status_code == 200
        cs = confirm_res.json()["humanAgentSuggestionResults"][0][
            "generateCompanionSuggestionsResponse"
        ]["companionSuggestion"]
        assert cs["toolCalls"][0]["toolCallResult"]["action"] == "reissue_card"
        assert cs["guidances"][0]["workflowState"] == {}


@pytest.mark.asyncio
async def test_player_persists_active_workflow_across_cues_and_restores_on_rewind() -> None:
    contract = load_contract(source_root=ROOT / "middleware/gateway/src")
    catalog = load_catalog(
        ROOT / "middleware/replay/recording-shapes/catalog.json", contract=contract
    )
    tape = compile_tape(
        ClickThru.model_validate_json((PACK / "click-thru.json").read_bytes()),
        package_id="replay-cymbal-compatibility",
        catalog=catalog,
        checklist=WorkflowDefinition.model_validate_json((PACK / "checklist.json").read_bytes()),
        event_delay_ms=1,
    )
    sink = _Sink()
    player = ReplayPlayer(tape=tape, conversation=CONV, notifier=sink)
    await player.seek(6)
    wf_before = player.latest_workflow()
    assert wf_before is not None
    assert wf_before["workflowState"]["state"] == "RUNNING"

    # Rewind to step 0 clears active workflow cleanly
    await player.restart()
    assert player.latest_workflow() is None

    # Invalid transition when no workflow is active raises WorkflowTransitionError
    with pytest.raises(WorkflowTransitionError):
        await player.apply_workflow_action({"action": "complete_step"})
    await player.aclose()


def test_recording_shapes_directory_is_byte_identical_to_git_head() -> None:
    proc = subprocess.run(
        ["git", "-C", str(ROOT), "diff", "--exit-code", "--", "middleware/replay/recording-shapes"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"recording-shapes modified:\n{proc.stdout}\n{proc.stderr}"
