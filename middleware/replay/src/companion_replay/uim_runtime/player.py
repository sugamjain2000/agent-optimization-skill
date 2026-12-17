"""Server-side cursor driving one tape through the replay notifier.

The player holds the next-step index, a per-step ``marks`` table capturing the
boundary state each step starts from, and the two background jobs the
transport needs: the paced play loop and the post-remount prefix refresh.

Seeking forward delivers the missing steps to the joined module. Seeking
backward truncates the boundary to ``marks[target]``, restores the room's
remembered lifecycle to that boundary, bumps the run id (so re-delivered
envelopes carry fresh message ids), then asks the host to remount the module
and re-delivers the prefix once the fresh join lands — verbatim relays, the
same bytes the module would have seen the first time.

Scripted asks never leave this runtime: ``reply()`` matches the module's own
``analyzeContent`` text against the compiled reply table, and
``tool_outcome()`` answers a tool CONFIRM with the resolved call the tape
already carries. No upstream provider call exists to make.
"""

from __future__ import annotations

import asyncio
import copy
import json
import logging
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from typing import Any, Protocol, cast

from companion_replay.evidence import canonical_json
from companion_replay.uim_runtime.tape import (
    TOPIC_LIFECYCLE,
    TOPIC_MESSAGE,
    TOPIC_SUGGESTION,
    ReplayTape,
    TapeStep,
    substitute,
)
from companion_replay.uim_runtime.workflow_state import (
    WorkflowTransitionError,
    merge_persisted_workflow,
    reduce_replay_workflow_action,
)
from companion_replay.uim_runtime.workflow_wire import (
    local_tool_confirmation_reply,
    workflow_guidance,
)

LOG = logging.getLogger(__name__)
_STOPWORDS = frozenset(
    {
        "the",
        "and",
        "for",
        "with",
        "that",
        "this",
        "what",
        "when",
        "where",
        "how",
        "can",
        "does",
        "are",
        "was",
        "from",
        "into",
        "about",
    }
)


def _content_tokens(text: str) -> set[str]:
    return {
        tok
        for tok in re.findall(r"[a-z0-9]+", text.lower())
        if len(tok) >= 3 and tok not in _STOPWORDS
    }


def _has_pending_confirm_gate(guidances: list[Any]) -> bool:
    for g in guidances:
        if not isinstance(g, Mapping):
            continue
        for tc in g.get("toolCalls") or []:
            if not isinstance(tc, Mapping):
                continue
            info = tc.get("toolCallInfo")
            info_map = info if isinstance(info, Mapping) else tc
            if "toolCallResult" in info_map or "toolCallResult" in tc:
                continue
            call = info_map.get("toolCall")
            call_map = call if isinstance(call, Mapping) else info_map
            if str(call_map.get("state") or "").upper() == "NEEDS_CONFIRMATION":
                return True
    return False


def _now() -> str:
    return datetime.now(tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


class NotifierSink(Protocol):
    """The notifier surface the player needs; the real notifier satisfies it."""

    async def relay(
        self,
        data_type: str,
        *,
        conversation: str,
        data: str,
        publish_time: str | None,
        message_id: str,
    ) -> None: ...

    def restore_lifecycle(
        self,
        *,
        conversation: str,
        data: str | None,
        publish_time: str | None = None,
        message_id: str,
    ) -> None: ...

    async def wait_for_join(
        self, conversation: str, *, after: float, timeout: float = 20.0
    ) -> bool: ...


@dataclass
class _Mark:
    """Boundary state captured before a step ran — what truncation restores."""

    lifecycle_step: int | None  # last delivered lifecycle step index
    summary_step: int | None  # last delivered summary step index
    workflow_step: int | None  # last delivered workflowState step index
    message_step: int | None  # last delivered transcript step index
    active_workflow_json: str | None = None  # serialized wire workflowState at boundary


class ReplayPlayer:
    """One artifact's tape bound to one synthetic conversation."""

    def __init__(
        self,
        *,
        tape: ReplayTape,
        conversation: str,
        notifier: NotifierSink,
        join_timeout: float = 20.0,
    ):
        self.tape = tape
        self.conversation = conversation
        self._notifier = notifier
        self._join_timeout = join_timeout
        self.step = 0  # next undelivered step index
        self.run = 0  # bumped per backward seek; namespaces message ids
        self.playing = False
        self._marks: list[_Mark] = []
        self._edge = _Mark(None, None, None, None, None)
        self._active_workflow: dict[str, Any] | None = None
        self._action_seq = 0
        self._play_task: asyncio.Task[None] | None = None
        self._refresh_task: asyncio.Task[None] | None = None
        # The CONFIRM answer table, materialized with the bound conversation.
        self._outcomes = {
            substitute(record, conversation): [
                substitute(entry, conversation) for entry in entries
            ]
            for record, entries in tape.tool_outcomes.items()
        }

    @property
    def total(self) -> int:
        return len(self.tape.steps)

    @property
    def finished(self) -> bool:
        return self.step >= self.total

    def status(self) -> dict[str, Any]:
        return {
            "conversation": self.conversation,
            "step": self.step,
            "total": self.total,
            "playing": self.playing,
            "finished": self.finished,
            "beats": [
                {"step": beat.step, "title": beat.title} for beat in self.tape.beats
            ],
        }

    # -- Derived state the proxy reads -------------------------------------

    def _summary_at(self, index: int) -> dict[str, Any] | None:
        payload = self.tape.steps[index].payload
        answers = payload.get("generatorSuggestionAnswers")
        if not isinstance(answers, list) or not answers:
            return None
        return answers[0] if isinstance(answers[0], dict) else None

    def latest_summary(self) -> dict[str, Any] | None:
        """The last delivered summary push, for suggestConversationSummary."""
        index = self._edge.summary_step
        if index is None:
            return None
        answer = self._summary_at(index)
        if answer is None:
            return None
        suggestion = (answer.get("generatorSuggestion") or {}).get("summarySuggestion") or {}
        sections = suggestion.get("summarySections") or []
        return {
            "answerRecord": substitute(answer.get("answerRecord", ""), self.conversation),
            "sortedTextSections": sections,
            "textSections": {
                str(item.get("section")): item.get("summary")
                for item in sections
                if isinstance(item, dict)
            },
            "text": "\n\n".join(
                str(item.get("summary")) for item in sections if isinstance(item, dict)
            ),
        }

    def latest_workflow(self) -> dict[str, Any] | None:
        """The last delivered workflowState guidance, echoed on module actions."""
        if self._active_workflow is not None:
            return workflow_guidance(self._active_workflow)
        index = self._edge.workflow_step
        if index is None:
            return None
        results = self.tape.steps[index].payload.get("suggestionResults") or []
        guidances = (
            (results[0].get("generateCompanionSuggestionsResponse") or {}).get(
                "companionSuggestion"
            )
            or {}
        ).get("guidances") or []
        if not guidances:
            return None
        return cast(dict[str, Any], substitute(guidances[0], self.conversation))

    def reply(self, query: str) -> dict[str, Any]:
        """The scripted answer for a composer query, or an empty result set."""
        lowered = query.lower()
        for row in self.tape.replies:
            if row.match.lower() in lowered:
                return cast(dict[str, Any], substitute(row.response, self.conversation))
        query_tokens = _content_tokens(query)
        if len(query_tokens) >= 2:
            best_row = None
            best_ratio = 0.0
            for row in self.tape.replies:
                row_tokens = _content_tokens(row.match)
                if len(row_tokens) < 2:
                    continue
                overlap = len(query_tokens & row_tokens) / len(row_tokens)
                if overlap >= 0.6 and overlap > best_ratio:
                    best_ratio = overlap
                    best_row = row
            if best_row is not None:
                return cast(dict[str, Any], substitute(best_row.response, self.conversation))
        return {"humanAgentSuggestionResults": []}

    def tool_outcome(
        self,
        answer_record: str,
        request: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """The resolved toolCall entries for a CONFIRM'd gate, or empty."""
        entries = self._outcomes.get(answer_record)
        if entries is not None:
            record = answer_record.rsplit("/", 1)[-1]
            return {
                "humanAgentSuggestionResults": [
                    {
                        "generateCompanionSuggestionsResponse": {
                            "answerRecord": f"{self.conversation}/answerRecords/ar-confirm-{record}",
                            "suggestionIndex": 0,
                            "companionSuggestion": {
                                "toolCalls": entries,
                                "guidances": [
                                    {
                                        "toolCalls": entries,
                                        "workflowState": {},
                                    }
                                ],
                            },
                        }
                    }
                ]
            }
        if request is not None:
            local_reply = local_tool_confirmation_reply(request)
            if local_reply is not None:
                return local_reply
        return {"humanAgentSuggestionResults": []}

    async def apply_workflow_action(self, request: Mapping[str, Any]) -> dict[str, Any]:
        """Apply an interactive workflow action, relay to UIM, and return the response."""
        current = self._active_workflow
        if current is None:
            latest = self.latest_workflow()
            wf_candidate = latest.get("workflowState") if isinstance(latest, Mapping) else None
            current = dict(wf_candidate) if isinstance(wf_candidate, Mapping) else None
        if current is None:
            raise WorkflowTransitionError("No active workflow is available for this replay")

        updated = reduce_replay_workflow_action({"workflow_state": current}, request)
        self._active_workflow = updated
        self._edge.active_workflow_json = canonical_json(updated)
        wf_card = workflow_guidance(updated)
        digest = sha256(canonical_json(updated).encode()).hexdigest()[:12]
        answer_record = f"{self.conversation}/answerRecords/ar-wf-{digest}"
        entry = {
            "generateCompanionSuggestionsResponse": {
                "answerRecord": answer_record,
                "suggestionIndex": 0,
                "companionSuggestion": {"guidances": [wf_card]},
            }
        }
        self._action_seq += 1
        await self._notifier.relay(
            TOPIC_SUGGESTION,
            conversation=self.conversation,
            data=json.dumps(
                {
                    "conversation": self.conversation,
                    "participant": f"{self.conversation}/participants/customer",
                    "suggestionResults": [entry],
                }
            ),
            publish_time=_now(),
            message_id=f"replay-wf-{self.run}-{self._action_seq}",
        )
        return {"humanAgentSuggestionResults": [entry]}

    # -- Cursor machinery ---------------------------------------------------

    def _step_kind(self, step: TapeStep) -> str:
        if step.data_type == TOPIC_LIFECYCLE:
            return "lifecycle"
        if step.data_type == TOPIC_MESSAGE:
            return "message"
        if "generatorSuggestionAnswers" in step.payload:
            return "summary"
        results = step.payload.get("suggestionResults") or []
        for result in results:
            suggestion = (result.get("generateCompanionSuggestionsResponse") or {}).get(
                "companionSuggestion"
            ) or {}
            for guidance in suggestion.get("guidances") or []:
                if isinstance(guidance, dict) and guidance.get("workflowState"):
                    return "workflow"
        return "suggestion"

    def _capture(self, index: int) -> None:
        """marks[i] = the boundary state before step i runs."""
        while len(self._marks) <= index:
            self._marks.append(
                _Mark(
                    self._edge.lifecycle_step,
                    self._edge.summary_step,
                    self._edge.workflow_step,
                    self._edge.message_step,
                    self._edge.active_workflow_json,
                )
            )

    def _prepare_bound_payload(self, step: TapeStep, kind: str) -> dict[str, Any]:
        bound = cast(dict[str, Any], copy.deepcopy(substitute(step.payload, self.conversation)))
        if kind == "workflow":
            for result in bound.get("suggestionResults") or []:
                cs = (result.get("generateCompanionSuggestionsResponse") or {}).get(
                    "companionSuggestion"
                )
                if not isinstance(cs, dict):
                    continue
                for g in cs.get("guidances") or []:
                    if isinstance(g, dict) and isinstance(g.get("workflowState"), Mapping):
                        merged_wf = merge_persisted_workflow(
                            self._active_workflow, g["workflowState"]
                        )
                        g["workflowState"] = merged_wf
                        details = merged_wf.get("workflowDetails") or {}
                        if details.get("workflow") and not g.get("suggestedWorkflows"):
                            g["suggestedWorkflows"] = [
                                {
                                    "workflow": details["workflow"],
                                    "displayName": details.get("displayName", ""),
                                }
                            ]
                        self._active_workflow = merged_wf
                        self._edge.active_workflow_json = canonical_json(merged_wf)
        elif (
            step.data_type == TOPIC_SUGGESTION
            and "suggestionResults" in bound
            and self._active_workflow is not None
            and self._active_workflow.get("state") == "RUNNING"
        ):
            for result in bound.get("suggestionResults") or []:
                cs = (result.get("generateCompanionSuggestionsResponse") or {}).get(
                    "companionSuggestion"
                )
                if not isinstance(cs, dict):
                    continue
                guidances = cs.get("guidances")
                if not isinstance(guidances, list) or not guidances:
                    continue
                if any(isinstance(g, Mapping) and g.get("workflowState") for g in guidances):
                    continue
                if any(
                    isinstance(g, Mapping)
                    and g.get("workflowState") == {}
                    and not g.get("instructionSource")
                    for g in guidances
                ):
                    continue
                if not _has_pending_confirm_gate(guidances):
                    guidances.append(workflow_guidance(self._active_workflow))
        return bound

    async def _deliver(self, index: int, *, record: bool = True) -> None:
        """Mark the boundary, then relay the step's envelope with persisted workflow state."""
        if record:
            self._capture(index)
        step = self.tape.steps[index]
        kind = self._step_kind(step)
        bound = self._prepare_bound_payload(step, kind)
        await self._notifier.relay(
            step.data_type,
            conversation=self.conversation,
            data=json.dumps(bound),
            publish_time=_now(),
            message_id=f"replay-{self.run}-{index}",
        )
        if kind == "lifecycle":
            self._edge.lifecycle_step = index
        elif kind == "summary":
            self._edge.summary_step = index
        elif kind == "workflow":
            self._edge.workflow_step = index
        elif kind == "message":
            self._edge.message_step = index
        if record:
            self.step = index + 1

    def _truncate(self, target: int) -> None:
        """Restore the boundary to marks[target] and the room's lifecycle."""
        mark = self._marks[target]
        self._edge = _Mark(
            mark.lifecycle_step,
            mark.summary_step,
            mark.workflow_step,
            mark.message_step,
            mark.active_workflow_json,
        )
        self._active_workflow = (
            json.loads(mark.active_workflow_json) if mark.active_workflow_json else None
        )
        self._marks = self._marks[: target + 1]
        self.step = target
        lifecycle = (
            substitute(self.tape.steps[mark.lifecycle_step].payload, self.conversation)
            if mark.lifecycle_step is not None
            else None
        )
        self._notifier.restore_lifecycle(
            conversation=self.conversation,
            data=json.dumps(lifecycle) if lifecycle is not None else None,
            publish_time=_now(),
            message_id=f"replay-{self.run}-{mark.lifecycle_step}",
        )

    async def _refresh_prefix(self, upto: int, after: float) -> None:
        """Re-deliver the surviving prefix to the freshly remounted module.

        The remembered lifecycle already replayed at join time; this task then
        relays every surviving envelope — transcript turns included — so the
        new module renders exactly the prefix the cursor kept.
        """
        restored_wf = copy.deepcopy(self._active_workflow)
        try:
            joined = await self._notifier.wait_for_join(
                self.conversation, after=after, timeout=self._join_timeout
            )
            if not joined:
                LOG.warning("Replay prefix refresh timed out waiting for module re-join")
                return
            self._active_workflow = None
            for index in range(upto):
                await self._deliver(index, record=False)
            self._active_workflow = restored_wf
            self._edge.active_workflow_json = (
                canonical_json(restored_wf) if restored_wf is not None else None
            )
        except asyncio.CancelledError:
            raise
        except Exception:
            LOG.exception("Replay prefix refresh failed")

    def _cancel_tasks(self) -> None:
        for task in (self._play_task, self._refresh_task):
            if task is not None and not task.done():
                task.cancel()
        self._play_task = None
        self._refresh_task = None
        self.playing = False

    # -- Controls -----------------------------------------------------------

    async def play(self) -> dict[str, Any]:
        if self.playing or self.finished:
            return self.status()
        refresh = self._refresh_task
        if refresh is not None and not refresh.done():
            # Let a rewind's prefix relay land before new steps are delivered.
            try:
                await refresh
            except asyncio.CancelledError:
                pass
        self.playing = True

        async def run() -> None:
            try:
                while self.step < self.total:
                    step = self.tape.steps[self.step]
                    previous = self.tape.steps[self.step - 1].at_ms if self.step else 0
                    delay = (step.at_ms - previous) / 1000
                    if delay > 0:
                        await asyncio.sleep(delay)
                    await self._deliver(self.step)
            except asyncio.CancelledError:
                raise
            except Exception:
                LOG.exception("Replay playback failed")
            finally:
                self.playing = False

        self._play_task = asyncio.create_task(run())
        return self.status()

    def pause(self) -> dict[str, Any]:
        if self._play_task is not None and not self._play_task.done():
            self._play_task.cancel()
        self.playing = False
        return self.status()

    async def seek(self, target: int) -> dict[str, Any]:
        if not isinstance(target, int) or target < 0 or target > self.total:
            raise ValueError("step must be an integer inside the tape")
        self._cancel_tasks()
        if target > self.step:
            for index in range(self.step, target):
                await self._deliver(index)
            return {**self.status(), "remount": False}
        if target == self.step:
            return {**self.status(), "remount": False}
        if target >= len(self._marks):
            # No boundary was captured at the target — cannot truncate.
            raise ValueError("The tape has no state recorded at that step")
        self.run += 1
        self._truncate(target)
        after = asyncio.get_running_loop().time()
        self._refresh_task = asyncio.create_task(self._refresh_prefix(target, after))
        return {**self.status(), "remount": True}

    async def restart(self) -> dict[str, Any]:
        return await self.seek(0)

    async def aclose(self) -> None:
        self._cancel_tasks()
        tasks = [task for task in (self._play_task, self._refresh_task) if task is not None]
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)


__all__ = ["NotifierSink", "ReplayPlayer"]
