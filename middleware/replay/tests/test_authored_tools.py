"""Actual EXEC compatibility without treating authored tools as provider captures."""

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from companion_replay.compiler import compile_storyboard
from companion_replay.contract import load_contract
from companion_replay.evidence import load_catalog
from companion_replay.models import ClickThru, WorkflowDefinition
from companion_replay.presentation import PresentationSource, compile_presentation

ROOT = Path(__file__).resolve().parents[3]
PACK = ROOT / "middleware/replay/tests/fixtures/cymbal-compatibility"


def compile_frames(value=None):
    value = value or json.loads((PACK / "click-thru.json").read_text())
    contract = load_contract(source_root=ROOT / "middleware/gateway/src")
    catalog = load_catalog(ROOT / "middleware/replay/recording-shapes/catalog.json", contract=contract)
    result = compile_storyboard(
        ClickThru.model_validate(value),
        package_id="cymbal-air",
        catalog=catalog,
        contract=contract,
        checklist=WorkflowDefinition.model_validate_json((PACK / "checklist.json").read_text()),
    )
    return json.loads(result.model_dump_json())


def test_actual_eight_beat_cymbal_compiles_preserving_display_and_order():
    result = compile_frames()
    assert len(result["checkpoints"]) == 8
    payloads = [event["payload"] for event in result["events"]]
    workflow = next(p["workflow"] for p in payloads if p["type"] == "workflow_state")
    assert workflow["steps"][0]["state"] == "DONE"
    assert workflow["activeStepId"] == "confirm-need"
    assert workflow["steps"][0]["collectedVariables"] == {"bookingReference": "7QK2ZR"}
    gate = next(p["gate"] for p in payloads if p["type"] == "gate_pending")
    assert gate["riskLevel"] == "HIGH"
    assert gate["parameterSummary"]["amount"] == "$249.00"
    tools = [p["execution"] for p in payloads if p["type"] == "tool_execution"]
    assert {t["action"] for t in tools} == {"search_flights", "waive_change_fee", "confirm_rebooking"}
    frames = json.loads((PACK / "click-thru.json").read_text())
    assert tools[0]["resultPreview"] == frames["beats"][1]["tool"]["resultPreview"]
    assert tools[-1]["resultPreview"] == frames["beats"][7]["tool"]["resultPreview"]
    completed = next(
        i
        for i, p in enumerate(payloads)
        if p["type"] == "tool_execution"
        and p["execution"]["action"] == "waive_change_fee"
        and p["execution"]["state"] == "COMPLETED"
    )
    spoken = next(
        i
        for i, p in enumerate(payloads)
        if p["type"] == "human_message" and p["text"].startswith("No — we cancelled")
    )
    inquiry = next(i for i, p in enumerate(payloads) if p["type"] == "operator_inquiry")
    assert completed < spoken < inquiry
    track = compile_presentation(
        PresentationSource.model_validate_json((PACK / "presentation.json").read_text()), result
    )
    assert track["beats"][4]["cues"][0]["action"]["kind"] == "approve"
    assert compile_frames() == result


@pytest.mark.parametrize(
    "change",
    [
        {"inputs": {"apiKey": "secret"}},
        {"inputs": {"booking": {"raw": "object"}}},
        {"inputs": {"booking": "projects/secret/locations/us/conversations/123"}},
        {"resultPreview": '{"rawProviderResult":true}'},
        {"resultPreview": "x" * 2001},
        {"name": "projects/example/tools/private"},
        {"risk": "extreme"},
        {"result": {"status": "preview"}},
    ],
)
def test_authored_tools_reject_unsafe_or_ambiguous_display(change):
    value = json.loads((PACK / "click-thru.json").read_text())
    value["beats"][1]["tool"].update(change)
    with pytest.raises((ValidationError, ValueError)):
        compile_frames(value)


@pytest.mark.parametrize(
    "change", [{"state": "active", "step": "confirm-need"}, {"collect": {}}, {"step": "offer-options"}]
)
def test_initial_workflow_done_does_not_allow_skips_or_missing_values(change):
    value = json.loads((PACK / "click-thru.json").read_text())
    value["beats"][0]["checklist"].update(change)
    with pytest.raises(ValueError):
        compile_frames(value)


@pytest.mark.parametrize(
    "change",
    [
        {"ref": "other-execution"},
        {"name": "different_action"},
        {"inputs": {"amount": "$249.00"}},
        {"risk": "high"},
        {"state": "running"},
        {"resultPreview": None},
    ],
)
def test_confirmation_outcomes_require_matching_pending_identity_and_terminal_shape(change):
    value = json.loads((PACK / "click-thru.json").read_text())
    value["beats"][4]["tool"].update(change)
    with pytest.raises(ValueError):
        compile_frames(value)


def test_captured_pattern_masks_cannot_use_authored_projection_fields():
    from companion_replay.models import Tool

    for change in ({"name": "safe_action"}, {"risk": "high"}, {"resultPreview": "Visible"}):
        value = {
            "ref": "one",
            "pattern": "readonly-tool",
            "name": "safe-action",
            "label": "Inspect",
            "state": "completed",
            "inputs": {"member_id": "•••"},
        }
        value.update(change)
        with pytest.raises(ValueError):
            Tool.model_validate(value)


def test_progression_cannot_skip_a_later_step():
    value = json.loads((PACK / "click-thru.json").read_text())
    value["beats"][1]["checklist"]["step"] = "offer-options"
    with pytest.raises(ValueError, match="current active step"):
        compile_frames(value)


def test_authored_tool_admission_requires_pinned_owned_contract():
    from dataclasses import replace

    contract = load_contract(source_root=ROOT / "middleware/gateway/src")
    catalog = load_catalog(ROOT / "middleware/replay/recording-shapes/catalog.json", contract=contract)
    catalog = replace(
        catalog,
        contract_admissions=tuple(
            item for item in catalog.contract_admissions if item[0] != "authored-tool-display"
        ),
    )
    with pytest.raises(ValueError, match="authored-tool-display.*evidence"):
        compile_storyboard(
            ClickThru.model_validate_json((PACK / "click-thru.json").read_text()),
            package_id="cymbal-air",
            catalog=catalog,
            contract=contract,
            checklist=WorkflowDefinition.model_validate_json((PACK / "checklist.json").read_text()),
        )


def test_spoken_order_override_requires_both_spoken_reply_and_inquiry():
    value = json.loads((PACK / "click-thru.json").read_text())
    value["beats"][0]["agentBeforeInquiry"] = True
    with pytest.raises(ValueError, match="agentBeforeInquiry requires"):
        compile_frames(value)


def test_actual_google_reference_pack_compiles_without_inventing_speech():
    from companion_replay.authoring import check_story
    from companion_replay.package import ReplayConfig, load_selected_pack

    config = ReplayConfig(
        pack=ROOT / "middleware/replay/tests/fixtures/google-compatibility",
        catalog=ROOT / "middleware/replay/recording-shapes/catalog.json",
        contract_root=ROOT / "middleware/gateway/src",
    )
    artifact = load_selected_pack(config)
    assert check_story(config) == 2
    # Use the same immutable artifact bytes served to consumers.
    result = json.loads(artifact.recording_bytes)
    assert len(result["events"]) == 8
    assert len(result["checkpoints"]) == 2
    messages = [p["payload"] for p in result["events"] if p["payload"]["type"] == "human_message"]
    assert [(p["authorRole"], p["text"]) for p in messages] == [
        ("end_user", "I need help with a recent charge"),
        ("end_user", "I would like to speak with a specialist"),
    ]


def test_speech_before_inquiry_remains_a_valid_transcript_checkpoint():
    value = json.loads((PACK / "click-thru.json").read_text())
    value["beats"][4]["highlight"] = "transcript"
    result = compile_frames(value)
    assert result["checkpoints"][4]["target"]["surface"] == "transcript"
