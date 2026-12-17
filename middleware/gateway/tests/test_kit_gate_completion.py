"""UIM-72: the BFF closes its own confirm-then-execute loop for a kit gate.

``KitOperationRepository.begin_gate`` indexes the RUNNING placeholder it
appends by ``(conversation_id, tool_action)``; ``GateCompletion
.complete_gate_by_action`` finds that index and appends the COMPLETED event
under the same ``execution_id`` -- the provider never does this itself.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime

from companion_gateway.events.models import ToolExecutionEventPayload
from companion_gateway.events.stream import StreamGrant, is_event_visible, replay_visible_page
from companion_gateway.kit.gate_completion import GateCompletion, gate_action_index_path
from companion_gateway.kit.repository import GateDispatch, KitOperationRepository
from companion_gateway.runtime.documents import DocumentTransaction, InMemoryDocumentBackend
from companion_gateway.runtime.firestore_events import FirestoreEventRepository
from companion_gateway.runtime.store import StoredEventRecord

NAMESPACE = "demo-console"
NOW = datetime(2026, 8, 29, 16, 30, tzinfo=UTC)
CONVERSATION_ID = "call-00000001"
TOOL_CALL_ID = "tool-call-1"
TOOL_ACTION = "order_new_card"


class _Publisher:
    def __init__(self) -> None:
        self.records: list[StoredEventRecord] = []

    def publish(self, record: StoredEventRecord) -> None:
        self.records.append(record)


def _repository(backend: InMemoryDocumentBackend) -> KitOperationRepository:
    return KitOperationRepository(backend, namespace=NAMESPACE, clock=lambda: NOW)


def _completion(
    backend: InMemoryDocumentBackend,
    publisher: _Publisher,
    known_tool_outcomes: Mapping[str, tuple[str, ...]] | None = None,
) -> GateCompletion:
    return GateCompletion(
        backend,
        namespace=NAMESPACE,
        publisher=publisher,
        clock=lambda: NOW,
        known_tool_outcomes=known_tool_outcomes if known_tool_outcomes is not None else {TOOL_ACTION: ("preview",)},
    )


def _begin_gate(repository: KitOperationRepository) -> GateDispatch:
    return repository.begin_gate(
        conversation_id=CONVERSATION_ID,
        tool_call_id=TOOL_CALL_ID,
        action="CONFIRM",
        display_name="Order replacement card",
        tool="companion-tools",
        tool_action=TOOL_ACTION,
    )


def _tool_execution_events(backend: InMemoryDocumentBackend) -> list[ToolExecutionEventPayload]:
    prefix = f"namespaces/{NAMESPACE}/conversations/{CONVERSATION_ID}/events/"
    dumped = backend.dump()
    payloads = []
    for path in sorted(key for key in dumped if key.startswith(prefix)):
        envelope = dumped[path]["envelope"]
        if envelope.get("kind") == "tool.execution":
            payloads.append(ToolExecutionEventPayload.model_validate(envelope["payload"]))
    return payloads


def test_begin_gate_indexes_the_placeholder_by_conversation_and_tool_action() -> None:
    backend = InMemoryDocumentBackend()
    repository = _repository(backend)

    _begin_gate(repository)

    index_path = gate_action_index_path(NAMESPACE, CONVERSATION_ID, TOOL_ACTION)
    index_value = backend.get(index_path)
    assert index_value is not None
    assert index_value["tool_call_id"] == TOOL_CALL_ID


def test_complete_gate_by_action_appends_one_completed_event_and_clears_the_index() -> None:
    backend = InMemoryDocumentBackend()
    repository = _repository(backend)
    publisher = _Publisher()
    completion = _completion(backend, publisher)
    _begin_gate(repository)

    completed = completion.complete_gate_by_action(
        conversation_id=CONVERSATION_ID,
        tool_action=TOOL_ACTION,
        result_preview={"status": "preview", "card_ref": "card-ref-1"},
    )

    assert completed is True
    events = _tool_execution_events(backend)
    assert [event.execution.state for event in events] == ["RUNNING", "COMPLETED"]
    running, done = events
    assert done.execution.execution_id == running.execution.execution_id == TOOL_CALL_ID
    assert done.execution.action == TOOL_ACTION
    assert done.execution.result_preview is not None
    assert "card-ref-1" in done.execution.result_preview
    assert "Card ref: card-ref-1" in done.execution.result_receipt
    assert not done.execution.result_receipt.startswith("{")
    assert backend.get(gate_action_index_path(NAMESPACE, CONVERSATION_ID, TOOL_ACTION)) is None
    assert [record.envelope.payload.execution.state for record in publisher.records] == ["COMPLETED"]


def test_second_completion_is_a_silent_no_op() -> None:
    backend = InMemoryDocumentBackend()
    repository = _repository(backend)
    completion = _completion(backend, _Publisher())
    _begin_gate(repository)
    first = completion.complete_gate_by_action(
        conversation_id=CONVERSATION_ID,
        tool_action=TOOL_ACTION,
        result_preview={"status": "preview"},
    )
    before = backend.dump()

    second = completion.complete_gate_by_action(
        conversation_id=CONVERSATION_ID,
        tool_action=TOOL_ACTION,
        result_preview={"status": "preview"},
    )

    assert first is True
    assert second is False
    assert backend.dump() == before  # nothing appended on the no-op replay


def test_unknown_action_returns_false_and_writes_nothing() -> None:
    backend = InMemoryDocumentBackend()
    repository = _repository(backend)
    completion = _completion(backend, _Publisher())
    _begin_gate(repository)
    before = backend.dump()

    completed = completion.complete_gate_by_action(
        conversation_id=CONVERSATION_ID,
        tool_action="find_duplicate_cases",
        result_preview={"status": "preview"},
    )

    assert completed is False
    assert backend.dump() == before


def test_a_call_with_no_gate_at_all_returns_false_and_writes_nothing() -> None:
    backend = InMemoryDocumentBackend()
    completion = _completion(backend, _Publisher())

    completed = completion.complete_gate_by_action(
        conversation_id=CONVERSATION_ID,
        tool_action=TOOL_ACTION,
        result_preview={"status": "preview"},
    )

    assert completed is False
    assert backend.dump() == {}


def test_unrecognized_outcome_carries_no_receipt_instead_of_tool_completed() -> None:
    backend = InMemoryDocumentBackend()
    repository = _repository(backend)
    publisher = _Publisher()
    completion = _completion(backend, publisher, known_tool_outcomes={TOOL_ACTION: ("preview",)})
    _begin_gate(repository)

    completed = completion.complete_gate_by_action(
        conversation_id=CONVERSATION_ID,
        tool_action=TOOL_ACTION,
        result_preview={"status": "unrecognized_status", "card_ref": "card-ref-1"},
    )

    assert completed is True
    events = _tool_execution_events(backend)
    running, done = events
    assert done.execution.state == "COMPLETED"
    assert done.execution.result_receipt is None


def test_gate_tool_events_are_visible_to_agent_seat_only() -> None:
    """Row 01: gate tool execution events (running, failed, completed) are
    visible to the agent seat only; caller stream and replay receive none."""
    backend = InMemoryDocumentBackend()
    repository = _repository(backend)
    publisher = _Publisher()
    completion = _completion(backend, publisher)
    events_repo = FirestoreEventRepository(backend, namespace=NAMESPACE, conversation_id=CONVERSATION_ID)

    # 1. RUNNING placeholder from begin_gate
    running_dispatch = repository.begin_gate(
        conversation_id=CONVERSATION_ID,
        tool_call_id="tool-call-running",
        action="CONFIRM",
        display_name="Order card",
        tool="companion-tools",
        tool_action="order_new_card",
    )
    running_record = running_dispatch.records[0]

    # 2. FAILED gate execution from fail_gate_dispatch
    failed_dispatch = repository.begin_gate(
        conversation_id=CONVERSATION_ID,
        tool_call_id="tool-call-failed",
        action="CONFIRM",
        display_name="Order card",
        tool="companion-tools",
        tool_action="order_new_card_2",
    )
    failed_records = repository.fail_gate_dispatch(
        failed_dispatch, status=503, code="GATE_FAILED", outcome_unknown=False
    )
    assert len(failed_records) == 1
    failed_record = failed_records[0]

    # 3. COMPLETED gate execution from complete_gate_by_action
    repository.begin_gate(
        conversation_id=CONVERSATION_ID,
        tool_call_id="tool-call-completed",
        action="CONFIRM",
        display_name="Order card",
        tool="companion-tools",
        tool_action="order_new_card_3",
    )
    assert completion.complete_gate_by_action(
        conversation_id=CONVERSATION_ID,
        tool_action="order_new_card_3",
        result_preview={"status": "preview"},
    ) is True
    completed_record = publisher.records[-1]

    # Check visible_to on each stored record directly
    assert running_record.visible_to == frozenset({"agent"})
    assert failed_record.visible_to == frozenset({"agent"})
    assert completed_record.visible_to == frozenset({"agent"})

    caller_grant = StreamGrant(audience="caller")
    agent_grant = StreamGrant(audience="agent")

    # is_event_visible predicate: False for caller, True for agent
    assert is_event_visible(running_record, caller_grant) is False
    assert is_event_visible(running_record, agent_grant) is True
    assert is_event_visible(failed_record, caller_grant) is False
    assert is_event_visible(failed_record, agent_grant) is True
    assert is_event_visible(completed_record, caller_grant) is False
    assert is_event_visible(completed_record, agent_grant) is True

    # Replay page: caller sees 0 tool execution events; agent sees all 5 (3 begins + 1 fail + 1 complete)
    caller_page = replay_visible_page(events_repo, after_sequence=0, limit=100, grant=caller_grant)
    agent_page = replay_visible_page(events_repo, after_sequence=0, limit=100, grant=agent_grant)

    caller_tool_events = [r for r in caller_page.records if r.envelope.kind == "tool.execution"]
    assert caller_tool_events == []

    agent_tool_events = [r for r in agent_page.records if r.envelope.kind == "tool.execution"]
    agent_states = [r.envelope.payload.execution.state for r in agent_tool_events]
    assert "RUNNING" in agent_states
    assert "FAILED" in agent_states
    assert "COMPLETED" in agent_states


def test_release_gate_by_action_clears_the_index() -> None:
    """Row 07: release_gate_by_action removes the gate action index."""
    backend = InMemoryDocumentBackend()
    repository = _repository(backend)
    publisher = _Publisher()
    completion = _completion(backend, publisher)
    _begin_gate(repository)

    index_path = gate_action_index_path(NAMESPACE, CONVERSATION_ID, TOOL_ACTION)
    assert backend.get(index_path) is not None

    assert completion.release_gate_by_action(
        conversation_id=CONVERSATION_ID,
        tool_action=TOOL_ACTION,
    ) is True
    assert backend.get(index_path) is None

    # Idempotent release returns False
    assert completion.release_gate_by_action(
        conversation_id=CONVERSATION_ID,
        tool_action=TOOL_ACTION,
    ) is False


def test_terminal_provider_state_releases_action_for_next_proposal() -> None:
    """Row 07: When Agent Assist reports a gate tool as failed or cancelled,
    the gateway releases that action so the next proposal of the same action succeeds."""
    from companion_gateway.events.models import ToolExecutionRecordPayload
    from companion_gateway.runtime.firestore_events import EventAppend

    backend = InMemoryDocumentBackend()
    repository = _repository(backend)
    _begin_gate(repository)

    index_path = gate_action_index_path(NAMESPACE, CONVERSATION_ID, TOOL_ACTION)
    assert backend.get(index_path) is not None

    # Agent Assist reports FAILED state for the tool
    failed_execution = ToolExecutionRecordPayload(
        execution_id="tool-call-failed-from-provider",
        display_name="Order replacement card",
        tool="companion-tools",
        action=TOOL_ACTION,
        state="FAILED",
    )
    event = EventAppend(
        "tool.execution",
        ToolExecutionEventPayload(execution=failed_execution),
        visible_to=frozenset({"agent"}),
    )

    def plan_and_apply(tx: DocumentTransaction) -> None:
        plan = repository.prepare_provider_events(
            tx,
            conversation_id=CONVERSATION_ID,
            events=[event],
        )
        assert index_path in plan.gate_action_deletions
        event_repo = FirestoreEventRepository(backend, namespace=NAMESPACE, conversation_id=CONVERSATION_ID)
        records = event_repo.append_many_in_transaction(tx, plan.events)
        plan.apply(tx, records=records)

    backend.run_transaction(plan_and_apply)
    assert backend.get(index_path) is None

    # The next proposal of the same action can now begin without GATE_ACTION_PENDING
    next_dispatch = repository.begin_gate(
        conversation_id=CONVERSATION_ID,
        tool_call_id="tool-call-2",
        action="CONFIRM",
        display_name="Order replacement card",
        tool="companion-tools",
        tool_action=TOOL_ACTION,
    )
    assert next_dispatch.tool_call_id == "tool-call-2"
