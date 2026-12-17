"""Companion tool service behaviors: reads, previews, and workflow snapshots.

Exercises ``CompanionToolService``/``CompanionToolsRepository`` directly
against an in-memory document backend, seeding an active call the way the
real paired runtime would leave one, rather than driving the full HTTP
lifecycle (covered by ``test_companion_tools_routes.py``).
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import pytest

from companion_gateway.calls.models import (
    CallRecord,
    MediaReadinessRecord,
    ProviderBindingRecord,
    RoomLifecycleRecord,
)
from companion_gateway.calls.repository import CallLifecycleRepository
from companion_gateway.companion_tools.models import (
    CompanionToolError,
    FindDuplicateCasesRequest,
    MemberContextRequest,
    OrderNewCardRequest,
)
from companion_gateway.companion_tools.repository import CompanionToolsRepository
from companion_gateway.companion_tools.service import CompanionToolService
from companion_gateway.companion_tools.synthetic import member_directory
from companion_gateway.events.models import ToolExecutionEventPayload
from companion_gateway.kit.gate_completion import GateCompletion, gate_action_index_path
from companion_gateway.kit.repository import KitOperationRepository
from companion_gateway.runtime.documents import InMemoryDocumentBackend
from companion_gateway.runtime.store import StoredEventRecord

NAMESPACE = "demo-console"
PROJECT = "neutral-project"
LOCATION = "us"
CALL_ID = "call-0000000000000001"
CONVERSATION_ID = "11111111-1111-4111-8111-111111111111"
CONVERSATION_NAME = f"projects/{PROJECT}/locations/{LOCATION}/conversations/{CONVERSATION_ID}"

DANA = "CH-40218"
CASEY = "CH-55182"


def _backend_and_calls() -> tuple[InMemoryDocumentBackend, CallLifecycleRepository]:
    backend = InMemoryDocumentBackend()
    calls = CallLifecycleRepository(backend, namespace=NAMESPACE)
    return backend, calls


def _provider_binding() -> ProviderBindingRecord:
    return ProviderBindingRecord(
        conversation_id=CONVERSATION_ID,
        conversation_name=CONVERSATION_NAME,
        agent_participant_id="agent-participant-0001",
        agent_participant_name=f"{CONVERSATION_NAME}/participants/agent-participant-0001",
        caller_participant_id="caller-participant-0001",
        caller_participant_name=f"{CONVERSATION_NAME}/participants/caller-participant-0001",
    )


def _seed_active_call(
    backend: InMemoryDocumentBackend,
    calls: CallLifecycleRepository,
    *,
    call_id: str = CALL_ID,
    state: str = "active",
    provider_binding: ProviderBindingRecord | None = _provider_binding(),
) -> CallRecord:
    now = datetime.now(UTC)
    call = CallRecord(
        id=call_id,
        room_slug="demo-room",
        room_generation=1,
        owner_kind="paired",
        caller_session_id="caller-session-00001",
        agent_session_id="agent-session-000001",
        presenter_session_id=None,
        modality="chat",
        state=state,
        pair_binding_state="ready",
        provider_setup_state="ready" if provider_binding is not None else "not_started",
        provider_binding=provider_binding,
        media_readiness_state="not_required",
        media_readiness=MediaReadinessRecord(),
        media_setup_started=False,
        terminal_intent=None,
        offer_expires_at=now - timedelta(minutes=5),
        created_at=now - timedelta(minutes=5),
        updated_at=now,
        accepted_at=now - timedelta(minutes=4),
        active_at=now - timedelta(minutes=4),
        ended_at=None,
        failure_code=None,
    )
    backend.set(calls.call_path(call_id), call.model_dump(mode="python"))
    backend.set(
        calls.room_path,
        RoomLifecycleRecord(
            room_slug="demo-room",
            room_generation=1,
            active_call_id=call_id,
            updated_at=now,
        ).model_dump(mode="python"),
    )
    return call


def _service(
    backend: InMemoryDocumentBackend,
    calls: CallLifecycleRepository,
    *,
    complete_gate_by_action: Callable[..., bool] | None = None,
) -> CompanionToolService:
    repository = CompanionToolsRepository(backend, namespace=NAMESPACE, calls=calls)
    return CompanionToolService(
        repository=repository,
        directory=member_directory(),
        complete_gate_by_action=complete_gate_by_action,
    )


class _Publisher:
    def __init__(self) -> None:
        self.records: list[StoredEventRecord] = []

    def publish(self, record: StoredEventRecord) -> None:
        self.records.append(record)


def _tool_execution_events(backend: InMemoryDocumentBackend, call_id: str) -> list[ToolExecutionEventPayload]:
    prefix = f"namespaces/{NAMESPACE}/conversations/{call_id}/events/"
    dumped = backend.dump()
    payloads = []
    for path in sorted(key for key in dumped if key.startswith(prefix)):
        envelope = dumped[path]["envelope"]
        if envelope.get("kind") == "tool.execution":
            payloads.append(ToolExecutionEventPayload.model_validate(envelope["payload"]))
    return payloads


# --- Call resolution ---------------------------------------------------


def test_resolve_call_falls_back_to_the_current_call_on_an_unresolvable_session() -> None:
    backend, calls = _backend_and_calls()
    _seed_active_call(backend, calls)
    repository = CompanionToolsRepository(backend, namespace=NAMESPACE, calls=calls)

    # The CXAS sandbox's constant placeholder (UIM-13) never names a real
    # conversation; resolution must still fall through to the current call.
    resolved = repository.resolve_call("tool-execution-session-id")

    assert resolved.id == CALL_ID


def test_resolve_call_matches_the_current_calls_own_conversation_identity() -> None:
    backend, calls = _backend_and_calls()
    _seed_active_call(backend, calls)
    repository = CompanionToolsRepository(backend, namespace=NAMESPACE, calls=calls)

    by_uuid = repository.resolve_call(CONVERSATION_ID)
    by_full_name = repository.resolve_call(CONVERSATION_NAME)

    assert by_uuid.id == CALL_ID
    assert by_full_name.id == CALL_ID


def test_resolve_call_404s_with_no_current_call() -> None:
    backend, calls = _backend_and_calls()
    repository = CompanionToolsRepository(backend, namespace=NAMESPACE, calls=calls)

    with pytest.raises(CompanionToolError) as captured:
        repository.resolve_call(None)

    assert captured.value.status_code == 404
    assert captured.value.code == "PROVIDER_CALL_NOT_FOUND"


def test_resolve_call_409s_when_the_current_call_is_not_live() -> None:
    backend, calls = _backend_and_calls()
    _seed_active_call(backend, calls, state="offering", provider_binding=None)
    repository = CompanionToolsRepository(backend, namespace=NAMESPACE, calls=calls)

    with pytest.raises(CompanionToolError) as captured:
        repository.resolve_call(None)

    assert captured.value.status_code == 409
    assert captured.value.code == "PROVIDER_CALL_NOT_ACTIVE"


# --- get_member_context --------------------------------------------------


def test_get_member_context_returns_the_full_bounded_record() -> None:
    backend, calls = _backend_and_calls()
    _seed_active_call(backend, calls)
    service = _service(backend, calls)

    result = service.get_member_context(CONVERSATION_ID, MemberContextRequest(member_id=DANA))

    assert result.status == "ok"
    assert result.call_ref == CONVERSATION_NAME
    labels = {item.label for item in result.items}
    assert {"Card status", "Latest decline reason"} <= labels


def test_get_member_context_narrows_by_sub_ref() -> None:
    backend, calls = _backend_and_calls()
    _seed_active_call(backend, calls)
    service = _service(backend, calls)

    narrowed = service.get_member_context(
        CONVERSATION_ID,
        MemberContextRequest(member_id=DANA, card_ref="card-nonexistent"),
    )

    card_items = [item for item in narrowed.items if item.subject_ref.startswith("card-")]
    assert card_items == []  # unknown sub-ref degrades to no card items, not an error


def test_get_member_context_degrades_gracefully_for_an_unknown_member() -> None:
    backend, calls = _backend_and_calls()
    _seed_active_call(backend, calls)
    service = _service(backend, calls)

    result = service.get_member_context(CONVERSATION_ID, MemberContextRequest(member_id="ZZ-00000"))

    assert result.status == "not_available"
    assert result.items == []


def test_get_member_context_never_fails_on_an_unresolvable_session() -> None:
    backend, calls = _backend_and_calls()
    # No call seeded at all — the session cannot resolve to anything.
    service = _service(backend, calls)

    result = service.get_member_context("tool-execution-session-id", MemberContextRequest(member_id=DANA))

    assert result.status == "ok"
    assert result.call_ref is None  # attribution failed silently; the read did not


# --- find_duplicate_cases / order_new_card (preview-only) -----------------


def test_find_duplicate_cases_matches_on_keyword_overlap() -> None:
    backend, calls = _backend_and_calls()
    _seed_active_call(backend, calls)
    service = _service(backend, calls)

    result = service.find_duplicate_cases(
        CONVERSATION_ID,
        FindDuplicateCasesRequest(member_id=DANA, summary="The member's card was declined at the pharmacy."),
    )

    assert result.preview_only is True
    assert {match.case_ref for match in result.matches} == {"cs-2026-0140"}


def test_find_duplicate_cases_degrades_to_no_matches_for_an_unknown_member() -> None:
    backend, calls = _backend_and_calls()
    _seed_active_call(backend, calls)
    service = _service(backend, calls)

    result = service.find_duplicate_cases(
        CONVERSATION_ID,
        FindDuplicateCasesRequest(member_id="ZZ-00000", summary="anything"),
    )

    assert result.matches == []


APPR_REF = "appr_test_reference_0000000000"


def _seed_pending_gate(
    backend: InMemoryDocumentBackend,
    call_id: str = CALL_ID,
    *,
    tool_action: str = "order_new_card",
    tool_call_id: str = "tool-call-1",
    approval_reference: str = APPR_REF,
    approved_parameters: dict[str, str] | None = None,
) -> None:
    kit_repository = KitOperationRepository(backend, namespace=NAMESPACE)
    kit_repository.begin_gate(
        conversation_id=call_id,
        tool_call_id=tool_call_id,
        action="CONFIRM",
        display_name="Order replacement card",
        tool="companion-tools",
        tool_action=tool_action,
        approval_reference=approval_reference,
        approved_parameters=approved_parameters if approved_parameters is not None else {"member_id": CASEY},
    )


def test_order_new_card_requires_a_valid_approval_reference() -> None:
    backend, calls = _backend_and_calls()
    _seed_active_call(backend, calls)
    service = _service(backend, calls)

    # Missing approval_reference
    with pytest.raises(CompanionToolError) as captured_missing:
        service.order_new_card(CONVERSATION_ID, OrderNewCardRequest(member_id=CASEY))
    assert captured_missing.value.status_code == 403
    assert captured_missing.value.code == "TOOL_APPROVAL_REQUIRED"

    # Non-appr_ prefix
    with pytest.raises(CompanionToolError) as captured_invalid:
        service.order_new_card(
            CONVERSATION_ID, OrderNewCardRequest(member_id=CASEY, approval_reference="invalid_ref")
        )
    assert captured_invalid.value.status_code == 403
    assert captured_invalid.value.code == "TOOL_APPROVAL_REQUIRED"


def test_order_new_card_without_a_pending_gate_is_refused() -> None:
    backend, calls = _backend_and_calls()
    _seed_active_call(backend, calls)
    gate_completion = GateCompletion(backend, namespace=NAMESPACE, publisher=_Publisher())
    service = _service(backend, calls, complete_gate_by_action=gate_completion.complete_gate_by_action)

    with pytest.raises(CompanionToolError) as captured:
        service.order_new_card(
            CONVERSATION_ID,
            OrderNewCardRequest(member_id=CASEY, approval_reference=APPR_REF),
        )
    assert captured.value.status_code == 403
    assert captured.value.code == "TOOL_APPROVAL_REQUIRED"


def test_order_new_card_with_mismatched_approval_reference_is_refused() -> None:
    backend, calls = _backend_and_calls()
    _seed_active_call(backend, calls)
    _seed_pending_gate(backend, CALL_ID, approval_reference=APPR_REF)
    gate_completion = GateCompletion(backend, namespace=NAMESPACE, publisher=_Publisher())
    service = _service(backend, calls, complete_gate_by_action=gate_completion.complete_gate_by_action)

    with pytest.raises(CompanionToolError) as captured:
        service.order_new_card(
            CONVERSATION_ID,
            OrderNewCardRequest(member_id=CASEY, approval_reference="appr_different_ref_1234567890"),
        )
    assert captured.value.status_code == 403
    assert captured.value.code == "TOOL_APPROVAL_REQUIRED"


def test_order_new_card_reused_approval_reference_is_refused() -> None:
    backend, calls = _backend_and_calls()
    _seed_active_call(backend, calls)
    _seed_pending_gate(backend, CALL_ID, approval_reference=APPR_REF)
    gate_completion = GateCompletion(backend, namespace=NAMESPACE, publisher=_Publisher())
    service = _service(backend, calls, complete_gate_by_action=gate_completion.complete_gate_by_action)

    # First execution succeeds and consumes the approval reference
    first = service.order_new_card(
        CONVERSATION_ID,
        OrderNewCardRequest(member_id=CASEY, approval_reference=APPR_REF),
    )
    assert first.status == "preview"

    # Second execution with same approval reference is refused (409 TOOL_APPROVAL_ALREADY_CONSUMED)
    with pytest.raises(CompanionToolError) as captured:
        service.order_new_card(
            CONVERSATION_ID,
            OrderNewCardRequest(member_id=CASEY, approval_reference=APPR_REF),
        )
    assert captured.value.status_code == 409
    assert captured.value.code == "TOOL_APPROVAL_ALREADY_CONSUMED"


def test_order_new_card_changed_argument_values_are_refused() -> None:
    backend, calls = _backend_and_calls()
    _seed_active_call(backend, calls)
    # Approved for CASEY ("CH-55182")
    _seed_pending_gate(backend, CALL_ID, approval_reference=APPR_REF, approved_parameters={"member_id": CASEY})
    gate_completion = GateCompletion(backend, namespace=NAMESPACE, publisher=_Publisher())
    service = _service(backend, calls, complete_gate_by_action=gate_completion.complete_gate_by_action)

    # Executed for DANA ("CH-40218")
    with pytest.raises(CompanionToolError) as captured:
        service.order_new_card(
            CONVERSATION_ID,
            OrderNewCardRequest(member_id=DANA, approval_reference=APPR_REF),
        )
    assert captured.value.status_code == 409
    assert captured.value.code == "TOOL_ARGUMENT_MISMATCH"
    # Invariant 4: Error names the field name, never values
    assert "member_id" in captured.value.message
    assert CASEY not in captured.value.message
    assert DANA not in captured.value.message


def test_order_new_card_second_pending_gate_untouched_on_refusal_and_completion() -> None:
    backend, calls = _backend_and_calls()
    _seed_active_call(backend, calls)
    # Seed gate 1 on order_new_card
    _seed_pending_gate(backend, CALL_ID, tool_action="order_new_card", approval_reference=APPR_REF)
    # Seed gate 2 on another action
    _seed_pending_gate(
        backend,
        CALL_ID,
        tool_action="other_action",
        tool_call_id="tool-call-other",
        approval_reference="appr_other_reference_000000",
    )
    gate_completion = GateCompletion(backend, namespace=NAMESPACE, publisher=_Publisher())
    service = _service(backend, calls, complete_gate_by_action=gate_completion.complete_gate_by_action)

    # Complete gate 1
    service.order_new_card(
        CONVERSATION_ID,
        OrderNewCardRequest(member_id=CASEY, approval_reference=APPR_REF),
    )

    # Gate 2 is untouched
    other_index = gate_action_index_path(NAMESPACE, CALL_ID, "other_action")
    assert backend.get(other_index) is not None


def test_find_duplicate_cases_does_not_complete_pending_gates() -> None:
    backend, calls = _backend_and_calls()
    _seed_active_call(backend, calls)
    _seed_pending_gate(backend, CALL_ID, tool_action="find_duplicate_cases", tool_call_id="tool-call-find")
    gate_completion = GateCompletion(backend, namespace=NAMESPACE, publisher=_Publisher())
    service = _service(backend, calls, complete_gate_by_action=gate_completion.complete_gate_by_action)

    result = service.find_duplicate_cases(
        CONVERSATION_ID,
        FindDuplicateCasesRequest(member_id=DANA, summary="The member's card was declined at the pharmacy."),
    )
    assert result.preview_only is True
    # The pending gate was NOT completed
    assert backend.get(gate_action_index_path(NAMESPACE, CALL_ID, "find_duplicate_cases")) is not None
    events = _tool_execution_events(backend, CALL_ID)
    assert [event.execution.state for event in events] == ["RUNNING"]


def test_order_new_card_completes_a_pending_gate_for_this_call() -> None:
    backend, calls = _backend_and_calls()
    _seed_active_call(backend, calls)
    _seed_pending_gate(backend, CALL_ID, approval_reference=APPR_REF)
    gate_completion = GateCompletion(backend, namespace=NAMESPACE, publisher=_Publisher())
    service = _service(backend, calls, complete_gate_by_action=gate_completion.complete_gate_by_action)

    preview = service.order_new_card(
        CONVERSATION_ID, OrderNewCardRequest(member_id=CASEY, approval_reference=APPR_REF)
    )

    assert preview.status == "preview"
    events = _tool_execution_events(backend, CALL_ID)
    assert [event.execution.state for event in events] == ["RUNNING", "COMPLETED"]
    assert events[1].execution.execution_id == "tool-call-1"
    assert events[1].execution.action == "order_new_card"
    assert events[1].execution.result_preview is not None
    assert "preview" in events[1].execution.result_preview


def test_order_new_card_prefers_the_fixtures_human_readable_card_ref() -> None:
    backend, calls = _backend_and_calls()
    _seed_active_call(backend, calls)
    _seed_pending_gate(
        backend,
        CALL_ID,
        approval_reference=APPR_REF,
        approved_parameters={"member_id": DANA},
    )
    gate_completion = GateCompletion(backend, namespace=NAMESPACE, publisher=_Publisher())
    service = _service(backend, calls, complete_gate_by_action=gate_completion.complete_gate_by_action)

    preview = service.order_new_card(
        CONVERSATION_ID, OrderNewCardRequest(member_id=DANA, approval_reference=APPR_REF)
    )

    assert preview.card_ref == "CARD-2026-4471"


def test_order_new_card_previews_even_for_an_unknown_member() -> None:
    backend, calls = _backend_and_calls()
    _seed_active_call(backend, calls)
    _seed_pending_gate(
        backend,
        CALL_ID,
        approval_reference=APPR_REF,
        approved_parameters={"member_id": "ZZ-00000"},
    )
    gate_completion = GateCompletion(backend, namespace=NAMESPACE, publisher=_Publisher())
    service = _service(backend, calls, complete_gate_by_action=gate_completion.complete_gate_by_action)

    preview = service.order_new_card(
        CONVERSATION_ID, OrderNewCardRequest(member_id="ZZ-00000", approval_reference=APPR_REF)
    )

    assert preview.status == "preview"
    assert preview.card_ref is None
    assert preview.address_on_file is None
