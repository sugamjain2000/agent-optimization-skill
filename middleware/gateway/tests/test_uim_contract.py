"""Optional UIM additions preserve old recordings and reject unbounded edits."""

import pytest
from pydantic import ValidationError

from companion_gateway.events.models import CitationPart, ToolExecutionRecordPayload
from companion_gateway.kit.models import KitError
from companion_gateway.kit.repository import KitOperationRepository
from companion_gateway.runtime.documents import InMemoryDocumentBackend


def test_older_citations_and_tool_records_remain_readable() -> None:
    assert CitationPart.model_validate({"type": "citation", "title": "Policy"}).source_kind is None
    record = ToolExecutionRecordPayload.model_validate(
        {
            "executionId": "old-tool",
            "displayName": "Look up policy",
            "state": "COMPLETED",
        }
    )
    assert record.review_parameters == {}
    assert record.result_receipt is None


@pytest.mark.parametrize(
    "addition",
    [
        {"reviewParameters": {"subject": "x" * 201}},
        {"reviewParameters": {"__proto__": "invalid"}},
        {"reviewParameters": {f"key_{index}": "x" for index in range(11)}},
        {"resultReceipt": "x" * 2001},
    ],
)
def test_tool_review_and_receipt_fields_are_bounded(addition: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        ToolExecutionRecordPayload.model_validate(
            {
                "executionId": "tool",
                "displayName": "Create case",
                "state": "NEEDS_CONFIRMATION",
                **addition,
            }
        )


def test_gate_identity_cannot_be_reused_for_a_conflicting_decision() -> None:
    backend = InMemoryDocumentBackend()
    repository = KitOperationRepository(backend, namespace="test")
    request = dict(
        conversation_id="call",
        tool_call_id="proposal",
        display_name="Create case",
        tool="case_tool",
        tool_action="create_case",
    )
    first = repository.begin_gate(**request, action="CONFIRM")
    before = backend.dump()
    assert repository.begin_gate(**request, action="CONFIRM").operation_id == first.operation_id
    with pytest.raises(KitError) as rejected:
        repository.begin_gate(**request, action="REJECT")
    assert rejected.value.code == "GATE_ALREADY_DECIDED"
    assert backend.dump() == before


def test_two_same_action_proposals_cannot_overwrite_the_receipt_destination() -> None:
    backend = InMemoryDocumentBackend()
    repository = KitOperationRepository(backend, namespace="test")
    request = dict(
        conversation_id="call",
        display_name="Create case",
        action="CONFIRM",
        tool="case_tool",
        tool_action="create_case",
    )
    repository.begin_gate(**request, tool_call_id="first")
    before = backend.dump()
    with pytest.raises(KitError) as rejected:
        repository.begin_gate(**request, tool_call_id="second")
    assert rejected.value.code == "GATE_ACTION_PENDING"
    assert backend.dump() == before
