"""Resolve the companion's domain tool operations against the call they target.

The read tools (`get_member_context`, `find_duplicate_cases`) resolve a member
purely by the model-supplied `member_id` and never fail on an unresolvable
session. Gated write/preview tools (`order_new_card`) verify the single-use
approval reference and complete the matching pending gate on the active call.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime

from companion_gateway.companion_tools.models import (
    CompanionToolError,
    DuplicateCaseMatch,
    DuplicateCaseResult,
    FindDuplicateCasesRequest,
    IdentityProbeResponse,
    MemberContextRequest,
    MemberContextResult,
    MemberDirectory,
    MemberRecord,
    OrderNewCardPreview,
    OrderNewCardRequest,
    ToolResultLimits,
)
from companion_gateway.companion_tools.repository import (
    KNOWN_SESSION_PLACEHOLDERS,
    CompanionToolsRepository,
)

CompleteGateByAction = Callable[..., bool]


class CompanionToolService:
    def __init__(
        self,
        *,
        repository: CompanionToolsRepository,
        directory: MemberDirectory,
        complete_gate_by_action: CompleteGateByAction | None = None,
    ) -> None:
        self.repository = repository
        self.directory = directory
        self._complete_gate_by_action = complete_gate_by_action

    def identity_probe(self, session_id: str) -> IdentityProbeResponse:
        self.repository.resolve_call(session_id)
        if session_id in KNOWN_SESSION_PLACEHOLDERS:
            raise CompanionToolError(
                422, "SESSION_PLACEHOLDER", "Session identifier is a placeholder."
            )
        return IdentityProbeResponse(
            session_format="provider_resource" if "/" in session_id else "provider_uuid"
        )

    def get_member_context(
        self,
        session_id: str,
        request: MemberContextRequest,
    ) -> MemberContextResult:
        record = self.directory.for_member(request.member_id)
        call_ref = self._attributed_call_ref(session_id)
        if record is None:
            return MemberContextResult(
                status="not_available",
                as_of=datetime.now(UTC),
                items=[],
                missing_data=[],
                agent_action=None,
                limits=ToolResultLimits(history_window_days=60, record_cap=20),
                source_refs=[],
                call_ref=call_ref,
            )
        context = record.full_context(
            card_ref=request.card_ref,
            account_ref=request.account_ref,
            claim_ref=request.claim_ref,
        )
        source_refs = list(
            dict.fromkeys(source_ref for item in context.items for source_ref in item.source_refs)
        )[:50]
        return MemberContextResult(
            **context.model_dump(mode="python"),
            limits=ToolResultLimits(history_window_days=60, record_cap=20),
            source_refs=source_refs,
            call_ref=call_ref,
        )

    def _attributed_call_ref(self, session_id: str) -> str | None:
        """Best-effort attribution; a resolution failure never fails the read."""
        try:
            call = self.repository.resolve_call(session_id)
        except CompanionToolError:
            return None
        return call.provider_binding.conversation_name if call.provider_binding else None

    def _resolved_call_id(self, session_id: str) -> str | None:
        """The console's own call id (the kit's `conversation_id`)."""
        try:
            return self.repository.resolve_call(session_id).id
        except CompanionToolError:
            return None

    def find_duplicate_cases(
        self,
        session_id: str,
        request: FindDuplicateCasesRequest,
    ) -> DuplicateCaseResult:
        record = self.directory.for_member(request.member_id)
        haystack = request.summary.casefold()
        matches = [
            DuplicateCaseMatch(case_ref=case.case_ref, summary=case.summary, status=case.status)
            for case in (record.case_history if record is not None else [])
            if any(keyword.casefold() in haystack for keyword in case.keywords)
        ]
        return DuplicateCaseResult(matches=matches)

    def order_new_card(
        self,
        session_id: str,
        request: OrderNewCardRequest,
    ) -> OrderNewCardPreview:
        if not request.approval_reference or not request.approval_reference.startswith("appr_"):
            raise CompanionToolError(403, "TOOL_APPROVAL_REQUIRED", "Approval reference is required.")
        call_id = self._resolved_call_id(session_id)
        if call_id is None or self._complete_gate_by_action is None:
            raise CompanionToolError(
                403, "TOOL_APPROVAL_REQUIRED", "Approval reference is invalid or no active call found."
            )
        record = self.directory.for_member(request.member_id)
        card_ref = self._primary_card_ref(record)
        reason = "Member-requested card replacement"
        self._complete_gate_by_action(
            conversation_id=call_id,
            tool_action="order_new_card",
            result_preview={"status": "preview", "card_ref": card_ref or "", "reason": reason},
            approval_reference=request.approval_reference,
            executed_parameters={"member_id": request.member_id},
        )
        return OrderNewCardPreview(
            member_id=request.member_id,
            card_ref=card_ref,
            reason=reason,
            address_on_file=record.address_on_file if record is not None else None,
        )

    @staticmethod
    def _primary_card_ref(record: MemberRecord | None) -> str | None:
        if record is None:
            return None
        if record.secondary_ids.card_ref is not None:
            return record.secondary_ids.card_ref
        card = record.contexts.get("card")
        if card is None or not card.items:
            return None
        return card.items[0].subject_ref

    def active_workflow_guidances(self, conversation_name: str) -> list[dict[str, object]]:
        """Shadow UIM workflowState synthesis is retired; always returns empty list."""
        return []

    def reemit_active_workflows(self, conversation_name: str) -> None:
        """No-op after retiring shadow UIM workflowState synthesis."""
        return None
