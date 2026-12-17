"""Compiler boundary checks against inspected canonical DTOs and real evidence.

All fixtures and canonical definitions belong to this repository. Detached
installation coverage supplies the projected canonical model files explicitly.
"""

import json
import subprocess
import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

from companion_replay.compiler import compile_storyboard
from companion_replay.contract import load_contract
from companion_replay.evidence import ShapeCatalog, load_catalog
from companion_replay.models import ClickThru, WorkflowDefinition

CONSOLE_ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture(scope="module")
def contract():
    return load_contract(source_root=CONSOLE_ROOT / "middleware/gateway/src")


@pytest.fixture
def catalog(contract):
    # References genuine recorded sequences. This test catalog is not a shipped
    # admission artifact and does not assert that unobserved shapes are verified.
    source = CONSOLE_ROOT / "demo-build/demo-example/03-build/companion-replay/recordings/declined-card.json"
    return ShapeCatalog.from_recording(
        source.read_bytes(),
        contract=contract,
        source_commit="fa9ee4dec1fd39f2f26287b7e9df3ad99963a3c8",
        source_recording="demo-build/demo-example/03-build/companion-replay/recordings/declined-card.json",
        admissions={
            "transcript": [1, 4],
            "guidance": [2, 7, 11, 19],
            "workflow-start": [6],
            "confirmed-tool": [11, 12, 13, 14, 15],
            "readonly-tool": [2, 3],
            "summary": [16],
        },
    )


def frames(beats):
    return ClickThru.model_validate({"schemaVersion": 2, "beats": beats})


def test_deterministic_contract_and_story_not_loaded(contract, catalog):
    authored = frames(
        [
            {"title": "Opening", "highlight": "transcript", "caller": "I need help."},
            {
                "title": "Guidance",
                "highlight": "guidance",
                "guidance": {
                    "title": "Inspect the record",
                    "action": "Find the issue",
                    "reply": "Let me check.",
                },
            },
            {
                "title": "Summary",
                "highlight": "summary",
                "summary": {"sections": {"situation": "A recorded issue", "resolution": "P"}},
            },
        ]
    )
    first = compile_storyboard(authored, package_id="example", catalog=catalog, contract=contract)
    second = compile_storyboard(authored, package_id="example", catalog=catalog, contract=contract)
    assert first.model_dump_json() == second.model_dump_json()
    result = json.loads(first.model_dump_json())
    assert result["schemaVersion"] == "companion_recording_v1"
    assert result["golden"] is None
    assert result["recordedAt"] == "2000-01-01T00:00:00Z"
    assert [event["sequence"] for event in result["events"]] == [1, 2, 3]
    assert result["checkpoints"][-1]["afterSequence"] == 3
    assert result["events"][1]["payload"]["suggestedAction"]["state"] == "NOT_STARTED"
    assert not any(event["payload"].get("authorRole") == "human_agent" for event in result["events"])


@pytest.mark.parametrize(
    "beat",
    [
        {
            "title": "Unknown",
            "highlight": "transcript",
            "caller": "Hi",
            "eventId": "wire",
        },
        {
            "title": "Conflict",
            "highlight": "reactive",
            "caller": "Hi",
            "ask": "Why?",
            "answer": "Yes",
            "cites": "policy",
        },
        {"title": "Orphan", "highlight": "reactive", "answer": "Yes"},
        {
            "title": "NaN",
            "highlight": "sentiment",
            "sentiment": {"score": float("nan"), "label": "neutral"},
        },
        {
            "title": "Nested",
            "highlight": "guidance",
            "guidance": {"title": "X", "action": "Y", "guidanceId": "wire"},
        },
    ],
)
def test_validation_rejects_authored_wire_and_bad_fields(beat):
    with pytest.raises(ValidationError):
        frames([beat])


def test_validation_rejects_unproven_shape(contract, catalog):
    authored = frames(
        [
            {
                "title": "Sentiment",
                "highlight": "sentiment",
                "sentiment": {"score": 0.1, "label": "neutral"},
            }
        ]
    )
    with pytest.raises(ValueError, match="beat 1.*sentiment.*evidence"):
        compile_storyboard(authored, package_id="example", catalog=catalog, contract=contract)


def test_validation_rejects_non_emitted_target(contract, catalog):
    authored = frames([{"title": "Wrong ring", "highlight": "summary", "caller": "Hello"}])
    with pytest.raises(ValueError, match="highlight"):
        compile_storyboard(authored, package_id="example", catalog=catalog, contract=contract)


def test_model_import_boundary_requires_explicit_existing_source(tmp_path):
    with pytest.raises(ValueError, match="canonical.*missing"):
        load_contract(source_root=tmp_path)


def test_model_import_boundary_has_no_gateway_application_import():
    program = """
import sys
from pathlib import Path
from companion_replay.contract import load_contract
contract = load_contract(source_root=Path(sys.argv[1]))
assert contract.recording_type.__name__ == 'CompanionRecordingV1'
assert set(name for name in sys.modules if name.startswith('companion_gateway')) == {
    'companion_gateway', 'companion_gateway.events',
    'companion_gateway.events.models',
}
"""
    completed = subprocess.run(
        [sys.executable, "-c", program, str(CONSOLE_ROOT / "middleware/gateway/src")],
        cwd=CONSOLE_ROOT / "middleware/replay/src",
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr


def confirmed_story():
    return frames(
        [
            {
                "title": "Review",
                "highlight": "gate",
                "guidance": {
                    "title": "Review the replacement",
                    "action": "Confirm with the caller",
                },
                "tool": {
                    "ref": "replacement",
                    "pattern": "confirmed-tool",
                    "name": "replace-card",
                    "label": "Replacement preview",
                    "state": "needs-confirmation",
                    "description": "Prepare a replacement preview.",
                    "inputs": {"member_id": "•••"},
                },
            },
            {
                "title": "Outcome",
                "highlight": "tools",
                "tool": {
                    "ref": "replacement",
                    "pattern": "confirmed-tool",
                    "name": "replace-card",
                    "label": "Replacement preview",
                    "state": "completed",
                    "result": {
                        "status": "preview",
                        "reason": "Requested replacement",
                        "card_ref": "EXAMPLE",
                    },
                },
            },
        ]
    )


def test_deterministic_confirmed_contract_preserves_identity_and_preview(contract, catalog):
    recording = compile_storyboard(
        confirmed_story(), package_id="example", catalog=catalog, contract=contract
    )
    result = recording.model_dump(mode="json", by_alias=True)
    payloads = [event["payload"] for event in result["events"]]
    assert [item["type"] for item in payloads] == [
        "proactive_guidance",
        "tool_execution",
        "gate_pending",
        "tool_execution",
        "tool_execution",
    ]
    executions = [payloads[index]["execution"] for index in (1, 3, 4)]
    assert [item["state"] for item in executions] == [
        "NEEDS_CONFIRMATION",
        "RUNNING",
        "COMPLETED",
    ]
    assert len({item["executionId"] for item in executions}) == 1
    execution_id = executions[0]["executionId"]
    assert payloads[0]["toolExecutions"][0]["executionId"] == execution_id
    assert (
        payloads[2]["gate"]["id"]
        == payloads[2]["gate"]["gateId"]
        == payloads[2]["gate"]["executionId"]
        == execution_id
    )
    assert payloads[2]["gate"]["riskLevel"] is None
    assert json.loads(executions[-1]["resultPreview"])["status"] == "preview"
    assert executions[-1]["executedAt"] == result["events"][-1]["occurredAt"]
    assert [item["afterSequence"] for item in result["checkpoints"]] == [3, 5]
    assert [item["target"]["entityId"] for item in result["checkpoints"]] == [
        execution_id,
        execution_id,
    ]


@pytest.mark.parametrize(
    "change, message",
    [
        ({"name": "different-action"}, "tool.ref"),
        ({"state": "failed"}, "tool-failure.*evidence"),
        ({"result": {"status": "ordered"}}, "preview-only"),
        ({"result": {"status": "preview", "raw-secret": "value"}}, "safe keys"),
        ({"inputs": {"member_id": "•••"}}, "outcome omits"),
    ],
)
def test_validation_rejects_invented_tool_lifecycle(change, message, contract, catalog):
    authored = confirmed_story().model_dump(mode="json")
    authored["beats"][1]["tool"].update(change)
    with pytest.raises(ValueError, match=message):
        compile_storyboard(
            ClickThru.model_validate(authored),
            package_id="example",
            catalog=catalog,
            contract=contract,
        )


def test_validation_rejects_unmasked_tool_inputs(contract, catalog):
    authored = confirmed_story().model_dump(mode="json")
    authored["beats"][0]["tool"]["inputs"] = {"member_id": "member-actual"}
    with pytest.raises(ValueError, match="masks this value"):
        compile_storyboard(
            ClickThru.model_validate(authored),
            package_id="example",
            catalog=catalog,
            contract=contract,
        )


def test_deterministic_guidance_content_and_delivery_ids(contract, catalog):
    guidance = {"title": "Check", "action": "Inspect the record"}
    authored = frames(
        [
            {"title": "First", "highlight": "guidance", "guidance": guidance},
            {"title": "Again", "highlight": "guidance", "guidance": guidance},
        ]
    )
    result = compile_storyboard(
        authored, package_id="example", catalog=catalog, contract=contract
    ).model_dump(mode="json", by_alias=True)
    first, second = [event["payload"] for event in result["events"]]
    assert first["contentId"] == second["contentId"]
    assert first["guidanceId"] != second["guidanceId"]
    assert result["checkpoints"][1]["target"]["entityId"] == second["guidanceId"]


def test_contract_initial_workflow_and_validation_of_later_transition(contract, catalog):
    checklist = WorkflowDefinition.model_validate(
        {
            "workflowId": "example-workflow",
            "displayName": "Example SOP",
            "steps": [
                {
                    "stepId": "identify",
                    "title": "Identify",
                    "requiredVariables": ["reason"],
                },
                {"stepId": "resolve", "title": "Resolve"},
            ],
        }
    )
    opening = {
        "title": "SOP",
        "highlight": "workflow",
        "checklist": {"step": "identify", "state": "active"},
    }
    result = compile_storyboard(
        frames([opening]),
        package_id="example",
        catalog=catalog,
        contract=contract,
        checklist=checklist,
    ).model_dump(mode="json", by_alias=True)
    workflow = result["events"][0]["payload"]["workflow"]
    assert [step["state"] for step in workflow["steps"]] == ["ACTIVE", "NOT_STARTED"]
    assert result["checkpoints"][0]["target"]["entityId"] == workflow["workflowId"]
    with pytest.raises(ValueError, match="workflow-progression.*evidence"):
        compile_storyboard(
            frames(
                [
                    opening,
                    {**opening, "checklist": {"step": "identify", "state": "done"}},
                ]
            ),
            package_id="example",
            catalog=catalog,
            contract=contract,
            checklist=checklist,
        )


@pytest.mark.parametrize(
    "source_recording",
    [
        "../secret.json",
        "/tmp/recording.json",
        "https://example.com/x",
        "dir\\file.json",
    ],
)
def test_validation_rejects_unsafe_evidence_paths(source_recording, contract):
    with pytest.raises(ValueError, match="unsafe evidence"):
        ShapeCatalog.from_recording(
            b"{}",
            contract=contract,
            source_commit="a" * 40,
            source_recording=source_recording,
            admissions={},
        )


def test_validation_admission_checks_actual_gate_identity(contract):
    source = CONSOLE_ROOT / "demo-build/demo-example/03-build/companion-replay/recordings/declined-card.json"
    altered = json.loads(source.read_bytes())
    altered["events"][12]["payload"]["gate"]["executionId"] = "unrelated-execution"
    with pytest.raises(ValueError, match="matching gate identity"):
        ShapeCatalog.from_recording(
            json.dumps(altered).encode(),
            contract=contract,
            source_commit="a" * 40,
            source_recording="recordings/example.json",
            admissions={"confirmed-tool": [11, 12, 13, 14, 15]},
        )


def test_validation_rejects_v1_unknown_sources_and_non_https():
    with pytest.raises(ValidationError):
        ClickThru.model_validate(
            {
                "schemaVersion": 1,
                "beats": [{"title": "X", "highlight": "transcript", "caller": "Hello"}],
            }
        )
    with pytest.raises(ValidationError, match="unknown source"):
        frames(
            [
                {
                    "title": "Q",
                    "highlight": "reactive",
                    "ask": "Why?",
                    "answer": "Because",
                    "cites": "missing",
                }
            ]
        )
    with pytest.raises(ValidationError, match="HTTPS"):
        ClickThru.model_validate(
            {
                "schemaVersion": 2,
                "sources": {"source": {"title": "Source", "url": "http://example.com"}},
                "beats": [{"title": "X", "highlight": "transcript", "caller": "Hello"}],
            }
        )


def test_deterministic_output_does_not_mutate_inputs(contract, catalog):
    authored = confirmed_story()
    before = authored.model_dump_json()
    original_catalog = catalog.selections
    compile_storyboard(authored, package_id="example", catalog=catalog, contract=contract)
    assert authored.model_dump_json() == before
    assert catalog.selections == original_catalog


def test_contract_loads_checked_in_catalog_with_actual_source_hash(contract):
    catalog = load_catalog(CONSOLE_ROOT / "middleware/replay/recording-shapes/catalog.json", contract=contract)
    compiled = compile_storyboard(confirmed_story(), package_id="example", catalog=catalog, contract=contract)
    assert len(compiled.model_dump()["events"]) == 5
    assert {name for name, _ in catalog.selections} == {
        "transcript",
        "guidance",
        "workflow-start",
        "confirmed-tool",
        "readonly-tool",
        "summary",
    }


@pytest.mark.parametrize(
    "tamper, message",
    [
        ("hash", "checksum"),
        ("origin", "origin"),
        ("fields", "allowedFields"),
        ("fixed", "fixedValues"),
        ("transition", "tool metadata"),
        ("path", "unsafe"),
    ],
)
def test_validation_catalog_metadata_cannot_invent_evidence(tmp_path, contract, tamper, message):
    source = CONSOLE_ROOT / "middleware/replay/recording-shapes"
    raw = json.loads((source / "catalog.json").read_bytes())
    raw["contractSources"] = []
    raw["contractShapes"] = []
    for entry in raw["shapes"]:
        entry["evidenceFile"] = "recording.json"
    (tmp_path / "recording.json").write_bytes((source / "sources/declined-card.json").read_bytes())
    first = raw["shapes"][0]
    if tamper == "hash":
        first["sourceSha256"] = "0" * 64
    elif tamper == "origin":
        first["origin"] = "gateway"
    elif tamper == "fields":
        first["allowedFields"].append("sentiment")
    elif tamper == "fixed":
        first["fixedValues"] = {"authorRole": "invented"}
    elif tamper == "transition":
        next(entry for entry in raw["shapes"] if entry["id"] == "confirmed-tool")["stateTransitions"] = [
            ["NEEDS_CONFIRMATION", "COMPLETED"]
        ]
    else:
        first["evidenceFile"] = "../recording.json"
    path = tmp_path / "catalog.json"
    path.write_text(json.dumps(raw))
    with pytest.raises(ValueError, match=message):
        load_catalog(path, contract=contract)
