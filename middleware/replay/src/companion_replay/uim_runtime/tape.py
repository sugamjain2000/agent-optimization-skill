"""Compile an authored pack into notifier-delivery steps: the tape.

Every step is one Socket.IO envelope in the provider's own payload shape — the
same bytes a live ``human-agent-assistant-event`` / ``new-message-event`` /
``conversation-lifecycle-event`` push would carry — with ``{conversation}``
placeholders the player substitutes at delivery time. Scripted reactive asks
are not envelopes: they compile into a reply table the local proxy answers
when the module's composer issues ``analyzeContent``.

Emission order inside a beat mirrors the canonical compiler: caller, workflow,
guidance/tool lifecycle, scripted replies, supplementary surfaces, summary,
explicit agent speech. Beats record their first step index; seeking lands on
those boundaries. A ``CONVERSATION_STARTED`` envelope always opens the tape and
``CONVERSATION_FINISHED`` closes it, matching the provider lifecycle the
module expects.

Surfaces with no provider-shaped carrier (blackboard chips, typed status
notices, sentiment) stay on the canonical recording; they are not dropped,
they are simply not part of this transport — the React players continue to
render them.
"""

from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from companion_replay.compiler import BASE_TIME, _digest
from companion_replay.evidence import ShapeCatalog, canonical_json
from companion_replay.models import ClickThru, Source, Tool, WorkflowDefinition
from companion_replay.workflow import AuthoredWorkflow

# Socket.IO topic names the connector's event-based library parses.
TOPIC_LIFECYCLE = "conversation-lifecycle-event"
TOPIC_MESSAGE = "new-message-event"
TOPIC_SUGGESTION = "human-agent-assistant-event"

# The placeholder every conversation-scoped resource name carries; the player
# substitutes the session's synthetic conversation at delivery time.
CONVERSATION = "{conversation}"
PARTICIPANT_AGENT = f"{CONVERSATION}/participants/agent"
PARTICIPANT_CUSTOMER = f"{CONVERSATION}/participants/customer"

DEFAULT_EVENT_DELAY_MS = 500


def substitute(value: Any, conversation: str) -> Any:
    """Replace ``{conversation}`` placeholders throughout a compiled payload."""
    if isinstance(value, str):
        return value.replace("{conversation}", conversation)
    if isinstance(value, list):
        return [substitute(item, conversation) for item in value]
    if isinstance(value, dict):
        return {key: substitute(item, conversation) for key, item in value.items()}
    return value


@dataclass(frozen=True)
class TapeStep:
    """One notifier delivery: the socket topic plus the provider payload."""

    at_ms: int
    data_type: str
    payload: dict[str, Any]


@dataclass(frozen=True)
class TapeBeat:
    """Seek boundary: the tape step index where this beat's deliveries start."""

    step: int
    title: str


@dataclass(frozen=True)
class ReplyRow:
    """One scripted answer the local proxy serves for a composer query."""

    match: str
    response: dict[str, Any]


@dataclass(frozen=True)
class ReplayTape:
    steps: tuple[TapeStep, ...]
    beats: tuple[TapeBeat, ...]
    replies: tuple[ReplyRow, ...]
    # toolCall.answerRecord (placeholder form) -> the resolved ``toolCalls``
    # entry delivered later in the tape; the proxy answers a CONFIRM with it.
    tool_outcomes: dict[str, list[dict[str, Any]]]


def _timestamp(at_ms: int) -> str:
    return (BASE_TIME + timedelta(milliseconds=at_ms)).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _message(name_seq: int, *, role: str, participant: str, text: str) -> dict[str, Any]:
    stamp = _timestamp(name_seq)
    return {
        "conversation": CONVERSATION,
        "type": "NEW_MESSAGE",
        "newMessagePayload": {
            "name": f"{CONVERSATION}/messages/m-{name_seq:04d}",
            "content": text,
            "languageCode": "en-US",
            "participant": participant,
            "participantRole": role,
            "createTime": stamp,
            "sendTime": stamp,
            "companionQuery": False,
        },
    }


def _grounding(source: Source | None) -> dict[str, Any] | None:
    if source is None:
        return None
    context: dict[str, Any] = {"title": source.title, "text": source.snippet}
    if source.url is not None:
        context["uri"] = source.url
    return {"groundingChunks": [{"retrievedContext": context}]}


def _answer_record(tag: str, value: object) -> str:
    return f"{CONVERSATION}/answerRecords/ar-{tag}-{_digest(value)[:16]}"


def _suggestion_entry(answer_record: str, *, suggestion: dict[str, Any]) -> dict[str, Any]:
    return {"generateCompanionSuggestionsResponse": {
        "answerRecord": answer_record,
        "suggestionIndex": 0,
        "companionSuggestion": suggestion,
    }}


def _suggestion_payload(
    entries: list[dict[str, Any]], *, participant: str
) -> dict[str, Any]:
    return {
        "conversation": CONVERSATION,
        "participant": participant,
        "suggestionResults": entries,
    }


def _guidance_wire(
    guidance: Any,
    *,
    sources: dict[str, Source],
    tool_calls: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Map an authored guidance to the provider's guidance message.

    ``suggestedAction``/``suggestedReply`` are scalar strings on the wire —
    object forms decode to ``[object Object]`` in the module (see
    docs/reference/google-ui-modules/ui-module-payloads.md).
    """
    instruction: dict[str, Any] = {"displayName": guidance.title}
    if guidance.when is not None:
        instruction["condition"] = guidance.when
    if guidance.steps:
        instruction["actions"] = [{"description": step} for step in guidance.steps]
    cited = sources.get(guidance.cites) if guidance.cites else None
    knowledge: dict[str, Any] = {}
    if cited is not None:
        knowledge = {
            "knowledgeArticleTitle": cited.title,
            "knowledgeSnippet": cited.snippet,
        }
        if cited.url is not None:
            knowledge["knowledgeArticleUrl"] = cited.url
    return {
        "instructionSource": instruction,
        "suggestedAction": guidance.action,
        "suggestedReply": guidance.reply,
        "groundingMetadata": _grounding(cited),
        "knowledgeSources": [knowledge] if knowledge else [],
        "suggestedQueriesAndAnswers": [
            {"query": ask.question, "answer": ask.answer} for ask in guidance.asks
        ],
        "suggestedWorkflows": [],
        "toolCalls": tool_calls or [],
        "workflowState": None,
    }


def _tool_call_info(
    tool: Tool,
    *,
    answer_record: str,
    at_ms: int,
    resolved: bool = False,
) -> dict[str, Any]:
    """One ``toolCalls[]`` entry; ``toolCall.state`` is only the confirm gate.

    The module mounts a tool card exclusively for ``NEEDS_CONFIRMATION``;
    outcome rides on ``toolCallResult`` — there is no COMPLETED state on the
    wire. Resolved calls keep ``NEEDS_CONFIRMATION`` so the card stays mounted
    (a ``TRIGGERED`` call with a result is invisible in the card list and would
    strand a failed card's error state). A bare ``running`` sighting uses
    ``TRIGGERED`` — tool history shows it mid-flight without a gate card.
    ``answerRecord`` is mandatory: the module asserts it non-null while
    building the tool map.
    """
    call: dict[str, Any] = {
        "tool": f"tools/{tool.name}",
        "toolDisplayName": tool.label,
        "toolDisplayDetails": tool.description,
        "action": tool.name,
        "inputParameters": dict(tool.inputs),
        "createTime": _timestamp(at_ms),
        "answerRecord": answer_record,
        "state": "NEEDS_CONFIRMATION"
        if resolved or tool.state in {"needs-confirmation", "completed", "failed"}
        else "TRIGGERED",
    }
    info: dict[str, Any] = {"toolCall": call}
    if not resolved:
        return {"toolCallInfo": info}
    result: dict[str, Any] = {
        "answerRecord": answer_record,
        "createTime": _timestamp(at_ms),
    }
    if tool.state == "failed":
        result["error"] = {
            "message": tool.error or "The recorded execution failed.",
            "retryable": bool(tool.retryable),
        }
    else:
        content = tool.result_preview
        if content is None and tool.result is not None:
            content = canonical_json(tool.result)
        result["content"] = content or ""
        result["rawContent"] = content or ""
    info["toolCallResult"] = result
    return {"toolCallInfo": info}


def _workflow_state_wire(
    snapshot: dict[str, Any], *, workflow_id: str, execution_id: str
) -> dict[str, Any]:
    """Provider ``workflowState`` from the canonical workflow snapshot."""
    steps: list[dict[str, Any]] = []
    variables: list[dict[str, Any]] = []
    for step in snapshot["steps"]:
        state = step["state"]
        details: dict[str, Any] = {"id": step["stepId"], "title": step["stepTitle"]}
        step_type = str(step.get("stepType") or "").strip().upper()
        if step_type and step_type != "STEP_TYPE_UNSPECIFIED":
            details["type"] = step_type
        if step.get("description"):
            details["subtitle"] = step["description"]
        actions = []
        if step["requiredVariables"] and step_type != "END_WORKFLOW":
            # Declared variables make the step's "Mark done" gate honest: the
            # module disables it until every named variable carries a value.
            actions = [
                {
                    "action": {
                        "humanAgentAction": {
                            "informationCollectionAction": {
                                "variables": [
                                    {"name": name, "stringType": {}}
                                    for name in step["requiredVariables"]
                                ]
                            }
                        }
                    },
                    "state": state,
                    "outcome": "SUCCESS" if state == "DONE" else "OUTCOME_UNSPECIFIED",
                }
            ]
        step_entry: dict[str, Any] = {
            "details": details,
            "state": state,
            "outcome": "SUCCESS" if state == "DONE" else "OUTCOME_UNSPECIFIED",
        }
        if step_type != "END_WORKFLOW":
            step_entry["actions"] = actions
        steps.append(step_entry)
        if step["collectedVariables"]:
            variables.append(
                {
                    "stepId": step["stepId"],
                    "variables": [
                        {"variable": {"name": name}, "value": value}
                        for name, value in step["collectedVariables"].items()
                    ],
                }
            )
    return {
        "state": snapshot["executionState"],
        "executionId": execution_id,
        "workflowDetails": {
            "workflow": workflow_id,
            "displayName": snapshot["workflowDisplayName"],
        },
        "steps": steps,
        "stepVariables": variables,
        "toolCallHistory": [],
    }


def _reactive_response(
    answer: str, *, source: Source | None, answer_record: str
) -> dict[str, Any]:
    response: dict[str, Any] = {
        "humanAgentSuggestionResults": [
            _suggestion_entry(
                answer_record,
                suggestion={
                    "reactiveResponse": {
                        "response": answer,
                        "groundingMetadata": _grounding(source),
                    }
                },
            )
        ]
    }
    return response


def compile_tape(
    frames: ClickThru,
    *,
    package_id: str,
    catalog: ShapeCatalog,
    checklist: WorkflowDefinition | None = None,
    event_delay_ms: int = DEFAULT_EVENT_DELAY_MS,
    beat_durations: list[int] | None = None,
) -> ReplayTape:
    """Emit the notifier tape for one authored pack; pure and deterministic.

    ``catalog`` drives the same sequential workflow state machine the
    canonical compiler uses. ``beat_durations`` optionally supplies per-beat
    on-screen durations (from the compiled presentation) so authored pacing
    survives onto the tape; each beat starts no earlier than the cumulative
    duration of the beats before it.
    """
    steps: list[TapeStep] = []
    beats: list[TapeBeat] = []
    replies: list[ReplyRow] = []
    outcomes: dict[str, list[dict[str, Any]]] = {}
    executions: dict[str, tuple[str, Tool]] = {}
    workflow_state = AuthoredWorkflow(checklist) if checklist is not None else None
    workflow_id = f"workflows/{checklist.workflow_id}" if checklist is not None else ""
    execution_id = f"exec-{_digest([package_id, 'workflow', workflow_id])[:16]}"
    clock = 0
    sequence = 0
    last_message: str | None = None

    def emit(data_type: str, payload: dict[str, Any]) -> None:
        nonlocal clock, sequence
        steps.append(TapeStep(at_ms=clock, data_type=data_type, payload=payload))
        sequence += 1
        clock += event_delay_ms

    def message(role: str, participant: str, text: str) -> None:
        nonlocal last_message
        last_message = f"{CONVERSATION}/messages/m-{sequence + 1:04d}"
        emit(TOPIC_MESSAGE, _message(sequence + 1, role=role, participant=participant, text=text))

    def suggestion(entries: list[dict[str, Any]], *, participant: str = PARTICIPANT_CUSTOMER) -> None:
        emit(TOPIC_SUGGESTION, _suggestion_payload(entries, participant=participant))

    def reply_row(question: str, answer: str, source: Source | None, tag: str) -> None:
        replies.append(
            ReplyRow(
                match=question,
                response=_reactive_response(
                    answer,
                    source=source,
                    answer_record=_answer_record("reply", [package_id, tag, question]),
                ),
            )
        )

    # The provider lifecycle open arrives before any participant traffic; the
    # module uses it (plus its own REST bootstrap) to paint the conversation.
    emit(TOPIC_LIFECYCLE, {"type": "CONVERSATION_STARTED", "conversation": CONVERSATION})

    beat_starts: list[int] = []
    cumulative = 0
    if beat_durations is not None:
        for index in range(len(frames.beats)):
            beat_starts.append(cumulative)
            cumulative += beat_durations[index] if index < len(beat_durations) else 0

    for index, beat in enumerate(frames.beats, 1):
        if beat_starts:
            clock = max(clock, beat_starts[index - 1])
        beats.append(TapeBeat(step=len(steps), title=beat.title))
        try:
            if beat.caller is not None:
                message("END_USER", PARTICIPANT_CUSTOMER, beat.caller)
            if beat.checklist is not None:
                if workflow_state is None:
                    raise ValueError("checklist: missing workflow definition")
                snapshot = workflow_state.apply(
                    beat.checklist,
                    workflow_id=workflow_id,
                    catalog=catalog,
                )
                suggestion(
                    [
                        _suggestion_entry(
                            _answer_record("workflow", [package_id, index]),
                            suggestion={
                                "guidances": [
                                    {
                                        "instructionSource": None,
                                        "suggestedAction": None,
                                        "suggestedReply": None,
                                        "groundingMetadata": None,
                                        "knowledgeSources": [],
                                        "suggestedQueriesAndAnswers": [],
                                        "suggestedWorkflows": [
                                            {
                                                "workflow": workflow_id,
                                                "displayName": snapshot["workflowDisplayName"],
                                            }
                                        ],
                                        "toolCalls": [],
                                        "workflowState": _workflow_state_wire(
                                            snapshot,
                                            workflow_id=workflow_id,
                                            execution_id=execution_id,
                                        ),
                                    }
                                ]
                            },
                        )
                    ]
                )

            tool_calls: list[dict[str, Any]] | None = None
            if beat.tool is not None:
                tool = beat.tool
                previous = executions.get(tool.ref)
                record = f"{CONVERSATION}/answerRecords/ar-tool-{tool.ref}-{_digest([package_id, tool.ref])[:16]}"
                if previous is None:
                    # First sighting of this execution: the confirmation gate
                    # or a finished one-shot card, delivered with display fields.
                    tool_calls = [
                        _tool_call_info(
                            tool,
                            answer_record=record,
                            at_ms=clock,
                            resolved=tool.state in {"completed", "failed"},
                        )
                    ]
                else:
                    record, _ = previous
                    # Gate resolution: the same answerRecord now carries the
                    # toolCallResult, so the mounted card flips to its outcome.
                    resolved = _tool_call_info(
                        tool, answer_record=record, at_ms=clock, resolved=True
                    )
                    outcomes[record] = [resolved]
                    tool_calls = [resolved]
                executions[tool.ref] = (record, tool)
            if beat.guidance is not None:
                suggestion(
                    [
                        _suggestion_entry(
                            _answer_record("guidance", [package_id, index]),
                            suggestion={
                                "guidances": [
                                    _guidance_wire(
                                        beat.guidance,
                                        sources=frames.sources,
                                        tool_calls=tool_calls,
                                    )
                                ]
                            },
                        )
                    ]
                )
                for ask in beat.guidance.asks:
                    reply_row(
                        ask.question,
                        ask.answer,
                        frames.sources.get(beat.guidance.cites)
                        if beat.guidance.cites
                        else None,
                        f"guidance-{index}",
                    )
            elif tool_calls:
                # A tool beat without guidance still rides the suggestion
                # carrier without blank text fields; empty workflowState keeps
                # UIM from rendering a blank "Suggestion"/"Coaching" card.
                suggestion(
                    [
                        _suggestion_entry(
                            _answer_record("tool", [package_id, index]),
                            suggestion={
                                "toolCalls": tool_calls,
                                "guidances": [
                                    {
                                        "toolCalls": tool_calls,
                                        "workflowState": {},
                                    }
                                ],
                            },
                        )
                    ]
                )
            if beat.ask is not None:
                reply_row(
                    beat.ask,
                    beat.answer or "",
                    frames.sources.get(beat.cites) if beat.cites else None,
                    f"beat-{index}",
                )
            if beat.smart_replies is not None:
                suggestion(
                    [
                        {
                            "suggestSmartRepliesResponse": {
                                "latestMessage": last_message,
                                "smartReplyAnswers": [
                                    {"reply": reply.text, "confidence": reply.confidence}
                                    for reply in beat.smart_replies
                                ],
                            }
                        }
                    ]
                )
            if beat.summary is not None:
                emit(
                    TOPIC_SUGGESTION,
                    {
                        "conversation": CONVERSATION,
                        "participant": PARTICIPANT_AGENT,
                        "generatorSuggestionAnswers": [
                            {
                                "answerRecord": _answer_record("summary", [package_id, index]),
                                "generatorSuggestion": {
                                    "summarySuggestion": {
                                        "summarySections": [
                                            {"section": section, "summary": text}
                                            for section, text in beat.summary.sections.items()
                                        ]
                                    }
                                },
                            }
                        ],
                    },
                )
            if beat.agent is not None:
                message("HUMAN_AGENT", PARTICIPANT_AGENT, beat.agent)
        except ValueError as error:
            raise ValueError(f"{package_id} beat {index}: {error}") from error

    emit(TOPIC_LIFECYCLE, {"type": "CONVERSATION_FINISHED", "conversation": CONVERSATION})
    return ReplayTape(
        steps=tuple(steps),
        beats=tuple(beats),
        replies=tuple(replies),
        tool_outcomes=outcomes,
    )
