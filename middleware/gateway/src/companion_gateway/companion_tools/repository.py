"""Resolve the call a companion tool operation targets."""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import UTC, datetime

from companion_gateway.calls.models import CallRecord
from companion_gateway.calls.repository import CallLifecycleRepository
from companion_gateway.companion_tools.models import CompanionToolError
from companion_gateway.runtime.documents import DocumentBackend

_LOGGER = logging.getLogger(__name__)

KNOWN_SESSION_PLACEHOLDERS = frozenset(
    {"tool-execution-session-id", "gka_end_user_metadata"}
)

Clock = Callable[[], datetime]
_LIVE_CALL_STATES = frozenset({"active", "reconnecting"})


def _clock() -> datetime:
    return datetime.now(tz=UTC)


def _is_live(call: CallRecord) -> bool:
    return (
        call.state in _LIVE_CALL_STATES
        and call.provider_setup_state == "ready"
        and call.provider_binding is not None
    )


class CompanionToolsRepository:
    """Call resolution for companion tool operations."""

    def __init__(
        self,
        backend: DocumentBackend,
        *,
        namespace: str,
        calls: CallLifecycleRepository,
        clock: Clock = _clock,
    ) -> None:
        if calls.backend is not backend:
            raise ValueError("companion tools require the call lifecycle backend")
        self._backend = backend
        self._namespace = namespace
        self._calls = calls
        self._clock = clock

    def resolve_call(self, session_id: str | None) -> CallRecord:
        """The call this tool call targets."""
        call = self._calls.current_call()
        if session_id and self._names_conversation(call, session_id):
            assert call is not None
            return self._require_live(call)
        if session_id in KNOWN_SESSION_PLACEHOLDERS:
            _LOGGER.info(
                "Companion tool session fallback for header class: ces_placeholder_session"
            )
        if call is None:
            raise CompanionToolError(404, "PROVIDER_CALL_NOT_FOUND", "Provider call not found.")
        return self._require_live(call)

    @staticmethod
    def _names_conversation(call: CallRecord | None, session_id: str) -> bool:
        if call is None or call.provider_binding is None:
            return False
        binding = call.provider_binding
        return session_id in {binding.conversation_id, binding.conversation_name}

    @staticmethod
    def _require_live(call: CallRecord) -> CallRecord:
        if not _is_live(call):
            raise CompanionToolError(409, "PROVIDER_CALL_NOT_ACTIVE", "Provider call is not active.")
        return call
