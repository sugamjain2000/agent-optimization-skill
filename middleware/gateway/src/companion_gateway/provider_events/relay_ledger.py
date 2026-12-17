"""Deduplicate inline/BiDi vs Pub/Sub UIM suggestions by Dialogflow answerRecord.

A live Companion suggestion can reach the gateway twice: inline/BiDi (from
``AnalyzeContent`` or ``BidiStreamingAnalyzeContent``) and again via Pub/Sub
(push on Cloud Run, pull in local dev). Whichever arrives first is relayed to
Google UI Modules; the cross-source copy is suppressed so the Assist panel never
renders duplicate cards.

Only cross-source (``inline`` vs ``pubsub``) deliveries are deduplicated:
- Replay tapes and hand-fired cues bypass this ledger so rewinds re-emit beats.
- Same-source Pub/Sub redeliveries remain at-least-once for the socket tail.
"""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Iterable
from threading import Lock
from typing import Any, Literal

RelaySource = Literal["inline", "pubsub"]
MAX_NAMES_PER_CONVERSATION = 256
MAX_TRACKED_CONVERSATIONS = 256


def answer_record(result: Any) -> str | None:
    """Extract the ``answerRecord`` name from a Companion suggestion result."""

    if not isinstance(result, dict):
        return None
    generated = result.get("generateCompanionSuggestionsResponse")
    if isinstance(generated, dict):
        name = generated.get("answerRecord")
        if isinstance(name, str) and name:
            return name
    answer = result.get("suggestionAnswer")
    if isinstance(answer, dict):
        name = answer.get("answerRecord")
        if isinstance(name, str) and name:
            return name
    return None


def answer_records(payload: Any) -> list[str]:
    """Return unique ``answerRecord`` names carried by an inline, BiDi, or Pub/Sub payload."""

    if not isinstance(payload, dict):
        return []
    combined: list[Any] = []
    for key in ("suggestionResults", "humanAgentSuggestionResults", "endUserSuggestionResults"):
        items = payload.get(key)
        if isinstance(items, list):
            combined.extend(items)
    names = (answer_record(item) for item in combined)
    return list(dict.fromkeys(name for name in names if name))


def claim(
    ledger_state: dict[str, list[str]],
    names: Iterable[str],
    source: RelaySource,
) -> bool:
    """Record that ``source`` relays ``names`` and return whether it should relay.

    Returns ``False`` only when every named ``answerRecord`` was already relayed
    by the opposite source (``inline`` vs ``pubsub``). Payloads naming no
    ``answerRecord`` are never suppressed.
    """

    unique_names = list(dict.fromkeys(name for name in names if name))
    if not unique_names:
        return True
    inline_seen = ledger_state.setdefault("inline", [])
    pubsub_seen = ledger_state.setdefault("pubsub", [])
    other = pubsub_seen if source == "inline" else inline_seen
    if all(name in other for name in unique_names):
        return False
    mine = inline_seen if source == "inline" else pubsub_seen
    mine.extend(name for name in unique_names if name not in mine)
    del mine[:-MAX_NAMES_PER_CONVERSATION]
    return True


class RelayLedger:
    """Bounded thread-safe per-conversation UIM answerRecord dedup ledger."""

    def __init__(self, *, max_conversations: int = MAX_TRACKED_CONVERSATIONS) -> None:
        self._max_conversations = max(1, max_conversations)
        self._lock = Lock()
        self._by_conversation: OrderedDict[str, dict[str, list[str]]] = OrderedDict()
        self._wrap_up_completed: OrderedDict[str, bool] = OrderedDict()

    def claim(
        self,
        conversation: str,
        names: Iterable[str],
        source: RelaySource,
    ) -> bool:
        if not conversation:
            return True
        with self._lock:
            state = self._by_conversation.get(conversation)
            if state is None:
                state = {"inline": [], "pubsub": []}
                self._by_conversation[conversation] = state
            else:
                self._by_conversation.move_to_end(conversation)
            while len(self._by_conversation) > self._max_conversations:
                self._by_conversation.popitem(last=False)
            return claim(state, names, source)

    def claim_payload(
        self,
        conversation: str,
        payload: Any,
        source: RelaySource,
    ) -> bool:
        return self.claim(conversation, answer_records(payload), source)

    def mark_wrap_up_completed(self, conversation: str) -> None:
        """Allow ``CONVERSATION_FINISHED`` lifecycle relay once agent wrap-up finishes."""

        if not conversation:
            return
        with self._lock:
            self._wrap_up_completed[conversation] = True
            self._wrap_up_completed.move_to_end(conversation)
            while len(self._wrap_up_completed) > self._max_conversations:
                self._wrap_up_completed.popitem(last=False)

    def is_wrap_up_completed(self, conversation: str) -> bool:
        with self._lock:
            return bool(self._wrap_up_completed.get(conversation, False))

    def clear(self, conversation: str) -> None:
        with self._lock:
            self._by_conversation.pop(conversation, None)
            self._wrap_up_completed.pop(conversation, None)


__all__ = [
    "MAX_NAMES_PER_CONVERSATION",
    "RelayLedger",
    "RelaySource",
    "answer_record",
    "answer_records",
    "claim",
]
