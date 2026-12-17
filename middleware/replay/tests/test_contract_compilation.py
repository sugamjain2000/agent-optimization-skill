"""Source-confirmed authored semantics are separate from captured provider events."""

import json
import shutil
from pathlib import Path

import pytest

from companion_replay.compiler import compile_storyboard
from companion_replay.contract import load_contract
from companion_replay.evidence import load_catalog
from companion_replay.models import ClickThru, WorkflowDefinition
from companion_replay.package import ReplayConfig, load_selected_pack
from companion_replay.validation import validate_recording

ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture
def contract():
    return load_contract(source_root=ROOT / "middleware/gateway/src")


@pytest.fixture
def catalog(contract):
    return load_catalog(ROOT / "middleware/replay/recording-shapes/catalog.json", contract=contract)


def compile(beats, contract, catalog, *, sources=None, checklist=None):
    frames = ClickThru.model_validate({"schemaVersion": 2, "beats": beats, "sources": sources or {}})
    raw = (
        compile_storyboard(
            frames, package_id="contract-story", catalog=catalog, contract=contract, checklist=checklist
        )
        .model_dump_json(by_alias=True)
        .encode()
    )
    validate_recording(raw, contract=contract)
    return json.loads(raw)


def test_saved_sources_admit_grounded_and_ungrounded_reactive_threads(contract, catalog):
    result = compile(
        [
            {
                "title": "Grounded",
                "highlight": "reactive",
                "ask": "What is the policy?",
                "answer": "Review this policy.",
                "cites": "policy",
            },
            {
                "title": "Follow up",
                "highlight": "reactive",
                "ask": "What next?",
                "answer": "Ask for the details.",
            },
        ],
        contract,
        catalog,
        sources={
            "policy": {
                "title": "Example policy",
                "url": "https://example.test/policy",
                "snippet": "An authored policy excerpt.",
            }
        },
    )
    for offset in (0, 5):
        events = [event["payload"] for event in result["events"][offset : offset + 5]]
        assert [event["type"] for event in events] == [
            "operator_inquiry",
            "operation_update",
            "operation_update",
            "companion_message",
            "operation_update",
        ]
        assert [events[i]["state"] for i in (1, 2, 4)] == ["submitted", "waiting", "completed"]
        assert len({event["operationId"] for event in events}) == 1
        assert result["checkpoints"][offset // 5]["target"]["entityId"] == events[3]["messageId"]
    assert result["events"][3]["payload"]["parts"][1]["type"] == "citation"
    assert len(result["events"][8]["payload"]["parts"]) == 1


def test_guidance_questions_and_sources_preserve_content(contract, catalog):
    result = compile(
        [
            {
                "title": "Guidance",
                "highlight": "guidance",
                "guidance": {
                    "title": "Review",
                    "action": "Check the record",
                    "cites": "policy",
                    "asks": [{"question": "What do we need?", "answer": "The claim reference."}],
                },
            }
        ],
        contract,
        catalog,
        sources={
            "policy": {
                "title": "Policy",
                "url": "https://example.test/policy",
                "snippet": "Keep the receipt.",
            }
        },
    )
    guidance = result["events"][0]["payload"]
    assert guidance["knowledgeSources"] == [
        {
            "title": "Policy",
            "uri": "https://example.test/policy",
            "sourceKind": None,
            "snippets": ["Keep the receipt."],
        }
    ]
    assert guidance["suggestedQuestions"] == [{"query": "What do we need?", "answer": "The claim reference."}]


def test_explicit_reply_clear_differs_from_omission_and_has_valid_target(contract, catalog):
    result = compile(
        [
            {"title": "Replies", "highlight": "replies", "smartReplies": [{"text": "Let me check."}]},
            {"title": "Retain", "highlight": "transcript", "agent": "Checking."},
            {"title": "Clear", "highlight": "transcript", "agent": "Checked.", "smartReplies": []},
        ],
        contract,
        catalog,
    )
    assert [e["payload"]["type"] for e in result["events"]] == [
        "smart_reply",
        "human_message",
        "smart_reply",
        "human_message",
    ]
    assert result["events"][2]["payload"]["replies"] == []
    with pytest.raises(ValueError, match="highlight"):
        compile([{"title": "Empty focus", "highlight": "replies", "smartReplies": []}], contract, catalog)


def definition():
    return WorkflowDefinition.model_validate(
        {
            "workflowId": "review",
            "displayName": "Review",
            "steps": [
                {"stepId": "identify", "title": "Identify", "requiredVariables": ["member"]},
                {"stepId": "resolve", "title": "Resolve", "requiredVariables": ["outcome"]},
            ],
        }
    )


def test_workflow_sequential_progression_preserves_collected_values(contract, catalog):
    result = compile(
        [
            {
                "title": "Start",
                "highlight": "workflow",
                "checklist": {"step": "identify", "state": "active", "collect": {"member": "Example"}},
            },
            {"title": "Next", "highlight": "workflow", "checklist": {"step": "identify", "state": "done"}},
            {
                "title": "Done",
                "highlight": "workflow",
                "checklist": {"step": "resolve", "state": "done", "collect": {"outcome": "Reviewed"}},
            },
        ],
        contract,
        catalog,
        checklist=definition(),
    )
    snapshots = [
        e["payload"]["workflow"] for e in result["events"] if e["payload"]["type"] == "workflow_state"
    ]
    assert len({s["workflowId"] for s in snapshots}) == 1
    assert [[step["state"] for step in s["steps"]] for s in snapshots] == [
        ["ACTIVE", "NOT_STARTED"],
        ["DONE", "ACTIVE"],
        ["DONE", "DONE"],
    ]
    assert snapshots[-1]["executionState"] == "COMPLETED"
    assert snapshots[-1]["steps"][0]["collectedVariables"] == {"member": "Example"}
    assert [
        e["payload"]["variables"] for e in result["events"] if e["payload"]["type"] == "blackboard_update"
    ] == [{"member": "Example"}, {"outcome": "Reviewed"}]


@pytest.mark.parametrize(
    "move,match",
    [
        ({"step": "resolve", "state": "active"}, "current active"),
        ({"step": "identify", "state": "done"}, "required variables"),
        ({"step": "identify", "state": "active", "collect": {"undeclared": "Value"}}, "declared required"),
    ],
)
def test_workflow_does_not_skip_or_invent_required_fields(contract, catalog, move, match):
    with pytest.raises(ValueError, match=match):
        compile(
            [
                {
                    "title": "Start",
                    "highlight": "workflow",
                    "checklist": {"step": "identify", "state": "active"},
                },
                {"title": "Move", "highlight": "workflow", "checklist": move},
            ],
            contract,
            catalog,
            checklist=definition(),
        )


def test_supplementary_surfaces_are_canonical_and_sentiment_is_attributed(contract, catalog):
    result = compile(
        [
            {
                "title": "Caller concern",
                "highlight": "sentiment",
                "caller": "I am worried.",
                "sentiment": {"score": -0.6, "label": "negative"},
                "chips": {"case_state": "reviewing"},
                "statuses": [
                    {"stage": "proactive", "state": "unavailable", "message": "Guidance is delayed."}
                ],
            }
        ],
        contract,
        catalog,
    )
    payloads = [e["payload"] for e in result["events"]]
    sentiment = next(p for p in payloads if p["type"] == "sentiment")
    assert sentiment["messageId"] == payloads[0]["messageId"]
    assert sentiment["sentiment"] == "NEGATIVE"
    assert payloads[-1]["code"] == "replay_proactive_unavailable"
    with pytest.raises(ValueError, match="preceding caller"):
        compile(
            [
                {
                    "title": "Unattributed",
                    "highlight": "sentiment",
                    "sentiment": {"score": 0.0, "label": "neutral"},
                }
            ],
            contract,
            catalog,
        )


def test_safe_failed_tool_is_distinct_from_unadmitted_result_projection(contract, catalog):
    beat = {
        "title": "Unavailable lookup",
        "highlight": "tools",
        "guidance": {"title": "Review", "action": "Try later."},
        "tool": {
            "ref": "lookup",
            "pattern": "readonly-tool",
            "name": "lookup",
            "label": "Lookup",
            "state": "failed",
            "inputs": {"member_id": "•••"},
            "error": "Lookup unavailable.",
            "retryable": True,
        },
    }
    result = compile([beat], contract, catalog)
    assert result["events"][0]["payload"]["toolExecutions"][0]["state"] == "FAILED"
    assert result["events"][1]["payload"]["execution"]["retryable"] is True
    beat["tool"]["result"] = {"raw_result": "Forbidden"}
    with pytest.raises(ValueError):
        compile([beat], contract, catalog)


def test_coverage_pack_compiles_all_fifteen_checkpoints():
    artifact = load_selected_pack(
        ReplayConfig(
            pack=ROOT / "middleware/replay/tests/fixtures/capability-coverage",
            contract_root=ROOT / "middleware/gateway/src",
            catalog=ROOT / "middleware/replay/recording-shapes/catalog.json",
        )
    )
    assert artifact.checkpoint_count == 15
    recording = json.loads(artifact.recording_bytes)
    assert recording["checkpoints"][-1]["afterSequence"] == artifact.event_count
    assert {event["payload"]["type"] for event in recording["events"]} >= {
        "proactive_guidance",
        "operator_inquiry",
        "operation_update",
        "companion_message",
        "workflow_state",
        "blackboard_update",
        "smart_reply",
        "sentiment",
        "companion_status",
        "tool_execution",
        "summary",
        "human_message",
    }
    assert json.loads(artifact.package_bytes)["sourceKind"] == "authored"


@pytest.mark.parametrize(
    "tamper,match",
    [
        ("bytes", "checksum"),
        ("selector", "selector"),
        ("fixture-class", "literal_error"),
        ("mapping", "unsupported"),
        ("reference", "unresolved"),
    ],
)
def test_contract_sources_fail_closed(tmp_path, contract, tamper, match):
    folder = tmp_path / "library"
    shutil.copytree(ROOT / "middleware/replay/recording-shapes", folder)
    path = folder / "catalog.json"
    manifest = json.loads(path.read_bytes())
    if tamper == "bytes":
        evidence = folder / manifest["contractSources"][0]["evidenceFile"]
        evidence.write_bytes(evidence.read_bytes() + b" changed")
    elif tamper == "selector":
        manifest["contractSources"][0]["selectors"] = ["invented source selector"]
    elif tamper == "fixture-class":
        manifest["contractSources"][0]["evidenceClass"] = "synthetic-fixture"
    elif tamper == "mapping":
        manifest["contractShapes"][0]["id"] = "arbitrary-new-provider-capability"
    else:
        manifest["contractShapes"][0]["sourceIds"] = ["missing-source"]
    path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match=match):
        load_catalog(path, contract=contract)


def test_contract_snapshots_match_recorded_sha256():
    from hashlib import sha256

    folder = ROOT / "middleware/replay/recording-shapes"
    manifest = json.loads((folder / "catalog.json").read_bytes())
    for source in manifest["contractSources"]:
        evidence_bytes = (folder / source["evidenceFile"]).read_bytes()
        assert sha256(evidence_bytes).hexdigest() == source["sourceSha256"]


@pytest.mark.parametrize("tamper,match", [("origin", "origin"), ("classes", "evidence classes")])
def test_contract_metadata_cannot_claim_a_different_owner(tmp_path, contract, tamper, match):
    folder = tmp_path / "library"
    shutil.copytree(ROOT / "middleware/replay/recording-shapes", folder)
    path = folder / "catalog.json"
    manifest = json.loads(path.read_bytes())
    if tamper == "origin":
        manifest["contractShapes"][0]["origin"] = "gateway-owned"
    else:
        manifest["contractShapes"][0]["sourceIds"] = ["owned-events"]
    path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match=match):
        load_catalog(path, contract=contract)


def test_confirmed_failure_clears_gate_and_retains_one_execution_identity(contract, catalog):
    result = compile(
        [
            {
                "title": "Confirm",
                "highlight": "gate",
                "guidance": {"title": "Review", "action": "Review the proposed preview."},
                "tool": {
                    "ref": "preview",
                    "pattern": "confirmed-tool",
                    "name": "preview",
                    "label": "Preview",
                    "state": "needs-confirmation",
                    "description": "Prepare a preview.",
                    "inputs": {"member_id": "•••"},
                },
            },
            {
                "title": "Failed",
                "highlight": "tools",
                "tool": {
                    "ref": "preview",
                    "pattern": "confirmed-tool",
                    "name": "preview",
                    "label": "Preview",
                    "state": "failed",
                    "error": "Preview unavailable.",
                    "retryable": False,
                },
            },
        ],
        contract,
        catalog,
    )
    executions = [
        e["payload"]["execution"] for e in result["events"] if e["payload"]["type"] == "tool_execution"
    ]
    assert [e["state"] for e in executions] == ["NEEDS_CONFIRMATION", "RUNNING", "FAILED"]
    assert len({e["executionId"] for e in executions}) == 1
    result["checkpoints"][-1]["target"] = result["checkpoints"][0]["target"]
    with pytest.raises(ValueError, match="not retained"):
        validate_recording(json.dumps(result).encode(), contract=contract)


def test_reactive_readonly_tool_stays_on_its_correlated_answer(contract, catalog):
    beat = {
        "title": "Lookup answer",
        "highlight": "reactive",
        "ask": "Can you check the record?",
        "answer": "The lookup was reviewed.",
        "tool": {
            "ref": "lookup",
            "pattern": "readonly-tool",
            "name": "lookup",
            "label": "Lookup",
            "state": "completed",
            "inputs": {"member_id": "•••"},
        },
    }
    result = compile([beat], contract, catalog)
    payloads = [event["payload"] for event in result["events"]]
    assert [p["type"] for p in payloads] == [
        "operator_inquiry",
        "operation_update",
        "operation_update",
        "tool_execution",
        "companion_message",
        "operation_update",
    ]
    answer = payloads[4]
    assert answer["operationId"] == payloads[0]["operationId"]
    assert answer["toolExecutions"][0] == payloads[3]["execution"]
    assert answer["toolExecutions"][0]["parameterSummary"] == {"member_id": "•••"}
    assert answer["toolExecutions"][0]["resultPreview"] is None
    beat["tool"]["result"] = {"status": "success", "arbitrary": "Not admitted"}
    with pytest.raises(ValueError):
        compile([beat], contract, catalog)


def test_reactive_confirmation_rejects_before_creating_a_stale_answer_attachment(contract, catalog):
    # Reactive confirmations are a known live shape. Replay cannot yet update
    # their embedded answer attachment when later telemetry resolves the gate.
    with pytest.raises(ValueError, match="reactive tool attachment supports only initial readonly-tool"):
        compile(
            [
                {
                    "title": "Confirm preview",
                    "highlight": "reactive",
                    "ask": "Can you prepare a preview?",
                    "answer": "Review the proposed preview.",
                    "tool": {
                        "ref": "preview",
                        "pattern": "confirmed-tool",
                        "name": "preview",
                        "label": "Preview",
                        "state": "needs-confirmation",
                        "description": "Prepare a preview.",
                        "inputs": {"member_id": "•••"},
                    },
                },
                {
                    "title": "Preview failed",
                    "highlight": "tools",
                    "tool": {
                        "ref": "preview",
                        "pattern": "confirmed-tool",
                        "name": "preview",
                        "label": "Preview",
                        "state": "failed",
                        "error": "Preview unavailable.",
                        "retryable": False,
                    },
                },
            ],
            contract,
            catalog,
        )
