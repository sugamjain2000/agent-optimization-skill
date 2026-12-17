"""Close the BFF's own confirm-then-execute loop for a kit gate (UIM-72).

When the agent approves a ``NEEDS_CONFIRMATION`` tool, ``KitOperationRepository
.begin_gate`` appends a RUNNING ``tool.execution`` placeholder and submits the
provider CONFIRM. The provider then executes the tool by calling one of OUR
OWN companion-tool routes -- but never publishes a COMPLETED tool call
afterward, so the RUNNING placeholder never resolves on its own.

``begin_gate`` additionally indexes that placeholder by ``(conversation_id,
tool_action)`` (``pendingGateByAction``) so the companion-tool route that
later serves the same action can find it here and append the COMPLETED event
under the same ``execution_id``, closing the loop without any provider
callback. ``gate_action_index_path`` is the single source of truth for that
document's path -- ``KitOperationRepository.begin_gate`` and
``GateCompletion.complete_gate_by_action`` must always agree on it.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import Any

from companion_gateway.companion_tools.models import CompanionToolError
from companion_gateway.events.models import ToolExecutionEventPayload, ToolExecutionRecordPayload
from companion_gateway.runtime.documents import DocumentBackend, DocumentTransaction
from companion_gateway.runtime.firestore_events import FirestoreEventRepository
from companion_gateway.runtime.store import CommittedEventPublisher, StoredEventRecord

Clock = Callable[[], datetime]

GATE_ACTION_INDEX_SCHEMA = "kit_gate_action_index_v1"
_RESULT_PREVIEW_LIMIT = 2_000


def _clock() -> datetime:
    return datetime.now(tz=UTC)


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def gate_action_index_path(namespace: str, conversation_id: str, tool_action: str) -> str:
    """Path of the pending-gate index document keyed by ``(conversation, tool_action)``.

    Mirrors ``KitOperationRepository._gate_mutation_path``'s shape. Shared
    verbatim between the writer (``begin_gate``) and the reader
    (``complete_gate_by_action``) -- it must stay byte-identical between the
    two call sites.
    """

    root = f"namespaces/{namespace}/components/kit"
    return f"{root}/conversations/{_digest(conversation_id)}/pendingGateByAction/{_digest(tool_action)}"


def gate_consumed_approval_path(namespace: str, approval_reference: str) -> str:
    """Path of the recorded consumed-approval document."""

    root = f"namespaces/{namespace}/components/kit"
    return f"{root}/consumedApprovals/{_digest(approval_reference)}"


def _encode_preview(result_preview: Mapping[str, str]) -> tuple[str, bool]:
    """Text-only, bounded projection -- never raw provider JSON (G2)."""

    encoded = json.dumps(
        dict(result_preview),
        ensure_ascii=True,
        allow_nan=False,
        separators=(",", ":"),
        sort_keys=True,
    )
    if len(encoded) > _RESULT_PREVIEW_LIMIT:
        return encoded[:_RESULT_PREVIEW_LIMIT], True
    return encoded, False


class GateCompletion:
    """Completes a gated tool call's RUNNING placeholder, exactly once."""

    def __init__(
        self,
        backend: DocumentBackend,
        *,
        namespace: str,
        publisher: CommittedEventPublisher,
        clock: Clock = _clock,
        known_tool_outcomes: Mapping[str, tuple[str, ...]] | None = None,
    ) -> None:
        self._backend = backend
        self._namespace = namespace
        self._publisher = publisher
        self._clock = clock
        self._known_tool_outcomes = known_tool_outcomes or {}

    def complete_gate_by_action(
        self,
        *,
        conversation_id: str,
        tool_action: str,
        result_preview: Mapping[str, str],
        approval_reference: str | None = None,
        executed_parameters: Mapping[str, str] | None = None,
    ) -> bool:
        """Append the COMPLETED event for the pending gate on ``tool_action``.

        Returns ``False`` (no event appended) when there is no pending gate
        for this ``(conversation_id, tool_action)`` -- the normal case for a
        tool call that was never gated -- or when it was already completed.
        A malformed index entry is a programming error and raises.
        """

        index_path = gate_action_index_path(self._namespace, conversation_id, tool_action)
        preview_text, truncated = _encode_preview(result_preview)
        known_outcomes = [
            k.casefold() for k in self._known_tool_outcomes.get(tool_action, ())
        ]
        outcome = result_preview.get("status") or result_preview.get("outcome")
        is_known = outcome is not None and outcome.strip().casefold() in known_outcomes
        receipt: str | None = None
        if is_known:
            raw_receipt = " · ".join(
                f"{key.replace('_', ' ').capitalize()}: {value}" for key, value in result_preview.items() if value
            )
            truncated = truncated or len(raw_receipt) > _RESULT_PREVIEW_LIMIT
            receipt = raw_receipt[:_RESULT_PREVIEW_LIMIT] or None

        def complete(transaction: DocumentTransaction) -> StoredEventRecord | None:
            consumed_path = (
                gate_consumed_approval_path(self._namespace, approval_reference)
                if approval_reference is not None
                else None
            )
            if consumed_path is not None:
                consumed_value = transaction.get(consumed_path)
                if consumed_value is not None:
                    raise CompanionToolError(
                        409,
                        "TOOL_APPROVAL_ALREADY_CONSUMED",
                        "Tool approval reference has already been consumed.",
                    )

            index_value = transaction.get(index_path)
            if index_value is None:
                if approval_reference is not None:
                    raise CompanionToolError(
                        403,
                        "TOOL_APPROVAL_REQUIRED",
                        "Approval reference is invalid or no pending gate found.",
                    )
                return None
            if index_value.get("schema_version") != GATE_ACTION_INDEX_SCHEMA:
                raise ValueError("pending gate action index has an unexpected schema")

            expected_appr = index_value.get("approval_reference")
            if expected_appr is not None:
                if approval_reference is None or approval_reference != expected_appr:
                    raise CompanionToolError(
                        403,
                        "TOOL_APPROVAL_REQUIRED",
                        "Approval reference does not match the pending gate.",
                    )

            raw_approved = index_value.get("approved_parameters")
            approved_parameters: dict[str, Any] = (
                dict(raw_approved) if isinstance(raw_approved, Mapping) else {}
            )
            if executed_parameters is not None:
                all_keys = sorted(set(approved_parameters.keys()) | set(executed_parameters.keys()))
                for key in all_keys:
                    if approved_parameters.get(key) != executed_parameters.get(key):
                        raise CompanionToolError(
                            409,
                            "TOOL_ARGUMENT_MISMATCH",
                            f"Executed tool arguments do not match approved parameters for {key!r}.",
                        )

            tool_call_id = index_value.get("tool_call_id")
            display_name = index_value.get("display_name")
            tool = index_value.get("tool")
            if (
                not isinstance(tool_call_id, str)
                or not tool_call_id
                or not isinstance(display_name, str)
                or not display_name
                or not isinstance(tool, str)
            ):
                raise ValueError("pending gate action index is invalid")

            events = FirestoreEventRepository(
                self._backend,
                namespace=self._namespace,
                conversation_id=conversation_id,
                clock=self._clock,
            )
            record = events.append_in_transaction(
                transaction,
                "tool.execution",
                ToolExecutionEventPayload(
                    execution=ToolExecutionRecordPayload(
                        execution_id=tool_call_id,
                        display_name=display_name,
                        tool=tool,
                        action=tool_action,
                        state="COMPLETED",
                        result_preview=preview_text,
                        result_receipt=receipt,
                        truncated=truncated,
                        executed_at=self._clock(),
                    )
                ),
                visible_to=frozenset({"agent"}),
            )
            transaction.delete(index_path)
            if consumed_path is not None:
                transaction.set(
                    consumed_path,
                    {
                        "consumed_at": self._clock().isoformat(),
                        "tool_action": tool_action,
                        "tool_call_id": tool_call_id,
                    },
                )
            return record

        record = self._backend.run_transaction(complete)
        if record is None:
            return False
        try:
            self._publisher.publish(record)
        except Exception:
            # Durable replay is authoritative; publish is best-effort, same
            # as KitOperationService._publish_committed.
            pass
        return True

    def release_gate_by_action(
        self,
        *,
        conversation_id: str,
        tool_action: str,
    ) -> bool:
        """Release the pending gate action index if present, without appending an event.

        Returns True if a pending gate index was deleted, False if none existed.
        """
        index_path = gate_action_index_path(self._namespace, conversation_id, tool_action)

        def release(transaction: DocumentTransaction) -> bool:
            index_value = transaction.get(index_path)
            if index_value is None:
                return False
            transaction.delete(index_path)
            return True

        return self._backend.run_transaction(release)


__all__ = ["GATE_ACTION_INDEX_SCHEMA", "GateCompletion", "gate_action_index_path"]
