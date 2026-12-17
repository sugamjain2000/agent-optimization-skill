import json
from pathlib import Path

import pytest

from companion_replay.contract import load_contract
from companion_replay.validation import validate_recording

ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture
def contract():
    return load_contract(source_root=ROOT / "middleware/gateway/src")


@pytest.fixture
def golden():
    return json.loads((ROOT / "demo-build/demo-example/03-build/companion-replay/recordings/declined-card.json").read_bytes())


@pytest.mark.parametrize(
    "field,value",
    [
        ("occurredAt", "2026-02-30T12:00:00Z"),
        ("occurredAt", "2026-01-01 12:00:00"),
        ("sequence", "1"),
        ("kind", "invented.kind"),
        ("schemaVersion", "old"),
    ],
)
def test_invalid_envelope_is_rejected_before_replay(golden, contract, field, value):
    golden["events"][0][field] = value
    with pytest.raises(ValueError):
        validate_recording(json.dumps(golden).encode(), contract=contract)


def test_pending_gate_is_not_a_valid_target_after_completion(golden, contract):
    gate = golden["checkpoints"][6]["target"]
    golden["checkpoints"][7]["target"] = gate
    with pytest.raises(ValueError, match="not retained"):
        validate_recording(json.dumps(golden).encode(), contract=contract)


def test_replaced_semantic_guidance_delivery_is_not_a_valid_target(golden, contract):
    first = golden["events"][1]["payload"]
    last = golden["events"][-1]["payload"]
    last["contentId"] = first["contentId"]
    golden["checkpoints"][-1]["target"]["entityId"] = first["guidanceId"]
    with pytest.raises(ValueError, match="not retained"):
        validate_recording(json.dumps(golden).encode(), contract=contract)


def test_duplicate_event_ids_and_mixed_conversation_are_rejected(golden, contract):
    golden["events"][1]["eventId"] = golden["events"][0]["eventId"]
    with pytest.raises(ValueError, match="IDs must be unique"):
        validate_recording(json.dumps(golden).encode(), contract=contract)
    golden["events"][1]["eventId"] = "unique-again"
    golden["events"][1]["conversationId"] = "other"
    with pytest.raises(ValueError, match="one conversation"):
        validate_recording(json.dumps(golden).encode(), contract=contract)


@pytest.mark.parametrize(
    "uri",
    [
        "https://user:s3cr3t@example.test/doc",
        "https://@example.test/doc",
        "http://example.test/doc",
        "javascript:alert(1)",
        "projects/private-project/locations/us/agents/private-agent",
        "https://dialogflow.googleapis.com/v2/projects/private-project/locations/us/agents/private-agent",
        " https://example.test/doc",
    ],
)
def test_imported_guidance_rejects_unsafe_citation_urls(golden, contract, uri):
    golden["events"][1]["payload"]["knowledgeSources"] = [
        {"title": "Captured source", "uri": uri, "snippets": []}
    ]
    with pytest.raises(ValueError, match="safe HTTPS") as caught:
        validate_recording(json.dumps(golden).encode(), contract=contract)
    assert uri not in str(caught.value)


def test_safe_imported_citation_is_validated_without_changing_bytes(golden, contract):
    golden["events"][1]["payload"]["knowledgeSources"] = [
        {"title": "Public documentation", "uri": "https://example.test/doc?a=1", "snippets": []}
    ]
    raw = json.dumps(golden).encode()
    parsed = validate_recording(raw, contract=contract)
    assert parsed.events[1].payload.knowledge_sources[0].uri == "https://example.test/doc?a=1"
