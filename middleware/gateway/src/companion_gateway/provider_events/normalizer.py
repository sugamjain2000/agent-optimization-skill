"""Normalize untrusted Agent Assist JSON into target-native event appends.

This module is a pure trust-boundary adapter. It validates provider resources,
projects only fields represented by ``companion_event_v1``, and returns an
internal correlation hint plus bounded appends. It does not persist, broadcast,
authorize a browser, or infer reactive-operation authority.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Any, Literal, cast
from urllib.parse import urlsplit

from companion_gateway.events.models import (
    CitationPart,
    CompanionMessageEventPayload,
    CompanionStatusEventPayload,
    ConfirmationGatePayload,
    GatePendingEventPayload,
    InstructionSourcePayload,
    KnowledgeSourcePayload,
    MessagePart,
    ProactiveGuidanceEventPayload,
    SentimentEventPayload,
    SmartReplyEntryPayload,
    SmartReplyEventPayload,
    SuggestedActionPayload,
    SuggestedQuestionPayload,
    SuggestedReplyPayload,
    TextPart,
    ToolExecutionEventPayload,
    ToolExecutionRecordPayload,
    ToolExecutionState,
    WorkflowStateEventPayload,
)
from companion_gateway.provider.dialogflow import (
    MAX_BUSINESS_PARAMETERS,
    MAX_PARAMETER_KEY_LENGTH,
    MAX_PARAMETER_VALUE_LENGTH,
)
from companion_gateway.provider_events.models import DecodedProviderEvent, InternalBidiProviderDelivery
from companion_gateway.provider_events.summary_translation import (
    normalize_provider_summary,
    normalize_provider_translations,
)
from companion_gateway.provider_events.workflow_state import (
    normalize_workflow_state as _normalize_workflow_state,
)
from companion_gateway.runtime.firestore_events import EventAppend

_PROJECT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_LOCATION = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
_RESOURCE_ID = r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}"
_CONVERSATION = re.compile(
    rf"^projects/(?P<project>[A-Za-z0-9][A-Za-z0-9._:-]{{0,127}})/"
    rf"locations/(?P<location>[a-z0-9][a-z0-9-]{{0,62}})/"
    rf"conversations/(?P<conversation>{_RESOURCE_ID})$"
)
_MESSAGE = re.compile(
    rf"^(?P<conversation>projects/(?P<project>[A-Za-z0-9][A-Za-z0-9._:-]{{0,127}})/"
    rf"locations/(?P<location>[a-z0-9][a-z0-9-]{{0,62}})/"
    rf"conversations/(?P<conversation_id>{_RESOURCE_ID}))/messages/"
    rf"(?P<message>{_RESOURCE_ID})$"
)
_PROFILE_RESOURCE_ID = r"[A-Za-z0-9_.:-]{1,128}"
_PROVIDER_RESOURCE_IN_TEXT = re.compile(
    r"projects/[A-Za-z0-9][A-Za-z0-9._:-]{0,127}/locations/"
    r"[a-z0-9][a-z0-9-]{0,62}/(?:"
    rf"conversationProfiles/{_PROFILE_RESOURCE_ID}|"
    r"(?:conversations|participants|messages|answerRecords|apps|tools)/"
    r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,500})"
)
_log = logging.getLogger(__name__)
_TOOL_STATES = frozenset({"TRIGGERED", "RUNNING", "NEEDS_CONFIRMATION", "COMPLETED", "FAILED", "CANCELLED"})
_MAX_RESULTS = 100
_MAX_GUIDANCES = 50
_MAX_EVENTS = 200
_MAX_TOOL_EXECUTIONS = 20
# The wire allows 50 message parts total; one is reserved for answer text.
_MAX_CITATIONS = 49
_MAX_SUMMARY_SECTIONS = 100
_MAX_COLLECTION_SCAN = 200
_SUGGESTION_TOP_LEVEL_KEYS = frozenset(
    {
        "conversation",
        "latestMessage",
        "suggestionResults",
        "humanAgentSuggestionResults",
        "endUserSuggestionResults",
        "generatorSuggestionAnswers",
        "type",
        # Routing metadata on every live companion delivery (seen 2026-09-05):
        # which participant's turn produced it, and for whom.
        "originatingParticipant",
        "participant",
    }
)
_RESULT_KEYS = frozenset(
    {
        "error",
        "generateCompanionSuggestionsResponse",
        "generateSuggestionsResponse",
        "suggestSmartRepliesResponse",
    }
)
# Dialogflow ConversationEvent.Type values the lifecycle topic delivers. All
# are known; only NEW_MESSAGE carries anything this console renders (sentiment).
_LIFECYCLE_EVENT_TYPES = frozenset(
    {
        "CONVERSATION_STARTED",
        "CONVERSATION_FINISHED",
        "HUMAN_INTERVENTION_NEEDED",
        "NEW_MESSAGE",
        "NEW_RECOGNITION_RESULT",
    }
)
_GENERATED_KEYS = frozenset({"latestMessage", "companionSuggestion", "answerRecord"})
_COMPANION_KEYS = frozenset(
    {
        "reactiveResponse",
        "guidances",
        "toolCalls",
        "toolCallInfo",
        "suggestedWorkflows",
        "suggested_workflows",
    }
)
_REACTIVE_KEYS = frozenset(
    {"response", "answer", "groundingMetadata", "toolCalls", "toolCallInfo", "inquiryId", "answerRecord"}
)
_SMART_REPLY_KEYS = frozenset({"smartReplyAnswers"})
_GUIDANCE_KEYS = frozenset(
    {
        "guidanceId",
        "id",
        "displayTitle",
        "title",
        "suggestedAction",
        "suggestedReply",
        "instructionSource",
        "knowledgeSources",
        "sources",
        "suggestedQueriesAndAnswers",
        "toolCalls",
        "toolCallInfo",
        "groundingMetadata",
        "workflowState",
        "workflow_state",
        "suggestedWorkflows",
        "suggested_workflows",
    }
)


class ProviderNormalizationError(ValueError):
    """Privacy-safe, typed rejection of an invalid provider delivery."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(f"provider normalization error: {code}")


@dataclass(frozen=True, slots=True)
class ProviderNormalizationConfiguration:
    """Exact provider deployment boundary accepted by this normalizer."""

    project_id: str
    location: str
    reviewable_tool_parameters: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    known_tool_outcomes: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    runnable_actions: frozenset[str] = field(default_factory=lambda: frozenset({"order_new_card"}))

    def __post_init__(self) -> None:
        if _PROJECT.fullmatch(self.project_id) is None or _LOCATION.fullmatch(self.location) is None:
            raise ValueError("provider normalization configuration is invalid")
        if not isinstance(self.runnable_actions, frozenset):
            object.__setattr__(self, "runnable_actions", frozenset(self.runnable_actions))


@dataclass(frozen=True, slots=True)
class ToolGateRecord:
    """Provider identity plus display fields for one tool execution.

    Server-internal only (kit gate C6): lets the gate resolve a browser
    ``tool_call_id`` (the same digest handed out as ``execution_id``) back to
    the provider's ``answerRecord`` and write an honest optimistic placeholder
    without ever echoing a provider resource to the browser.
    """

    answer_record: str
    display_name: str
    tool: str
    action: str
    # The tool call's own inputParameters, as the provider sent them. The
    # live CONFIRM (UIM-45's e12 spike) echoes these back on
    # `suggestionInput.parameters`; an empty map is rejected. Server-internal
    # like `answer_record` — the browser only ever sees the masked summary.
    input_parameters: Mapping[str, str] = field(default_factory=dict)
    state: ToolExecutionState | None = None


@dataclass(frozen=True, slots=True)
class ProviderCorrelationHints:
    """Internal resources plus browser-safe identities for later correlation.

    Full resource names are needed by the durable correlation repository but
    are intentionally excluded from repr. No operation or inquiry is inferred
    here; the repository remains the authority for that association.
    """

    conversation_hint: str
    message_hint: str | None
    provider_conversation_name: str = field(repr=False)
    latest_message_name: str | None = field(repr=False)
    # execution_id -> the provider's answerRecord and display fields for that
    # tool execution. Server-internal only (kit gate C6): never part of a
    # browser payload, and excluded from repr like the other raw resources on
    # this dataclass.
    tool_answer_records: Mapping[str, ToolGateRecord] = field(default_factory=dict, repr=False)


@dataclass(frozen=True, slots=True)
class ProviderNormalizationResult:
    """One bounded normalization result for the later ingress service."""

    outcome: Literal["events", "no_op"]
    correlation: ProviderCorrelationHints
    events: tuple[EventAppend, ...]


def _digest(prefix: str, value: str) -> str:
    return f"{prefix}-{hashlib.sha256(value.encode()).hexdigest()[:48]}"


def _identity(prefix: str, value: Mapping[str, Any]) -> str:
    canonical = json.dumps(value, ensure_ascii=True, separators=(",", ":"), sort_keys=True)
    return _digest(prefix, canonical)


def _text(value: object, maximum: int) -> str | None:
    if not isinstance(value, str):
        return None
    normalized = _PROVIDER_RESOURCE_IN_TEXT.sub("[provider resource]", value.strip())
    return normalized[:maximum] if normalized else None


def _raw_text(value: object, maximum: int) -> str | None:
    """Bound internal-only identity input without projecting it to a payload."""

    if not isinstance(value, str):
        return None
    normalized = value.strip()
    return normalized[:maximum] if normalized else None


_MAX_PARAMETER_SUMMARY = 10
_MASKED_PARAMETER = "\u2022\u2022\u2022"
_PARAMETER_KEY = re.compile(r"^[a-z][a-z0-9_]*$")


RESERVED_CONFIRM_KEYS: frozenset[str] = frozenset({
    "session_id",
    "x-ces-session-id",
    "x-ces-session-context",
    "session_context",
    "approval_reference",
    "confirmation_ref",
    "confirmation_reference",
})

_SAFE_OPERATIONAL_PARAMETER_KEYS: frozenset[str] = frozenset({
    "order_id",
    "account_id",
    "transaction_id",
    "tier",
    "amount",
    "credit_amount",
    "refund_amount",
    "plan_id",
    "imei",
    "status",
    "dispute_id",
    "claim_id",
    "ticket_id",
    "item_id",
    "sku",
    "currency",
    "category",
    "reason_code",
})

_SENSITIVE_PII_PARAMETER_KEYS: frozenset[str] = frozenset({
    "ssn",
    "tax_id",
    "dob",
    "date_of_birth",
    "card_number",
    "cvv",
    "pin",
})


def _parameter_summary(value: object) -> tuple[dict[str, str], bool]:
    """Project a tool call's ``inputParameters`` to the bounded key→value view
    the gate already uses. Safe non-PII operational arguments (``order_id``,
    ``account_id``, ``transaction_id``, ``tier``, ``amount``, ``plan_id``,
    ``imei``, ``status``) are preserved unmasked; sensitive PII keys (``ssn``,
    ``tax_id``, ``dob``, ``card_number``, ``cvv``, ``pin``) and arbitrary
    free-text strings are masked to ``•••``."""

    mapping = _mapping(value)
    if mapping is None:
        return {}, False
    summary: dict[str, str] = {}
    truncated = False
    for key, item in mapping.items():
        if not isinstance(key, str) or not _PARAMETER_KEY.fullmatch(key) or len(key) > 80:
            truncated = True
            continue
        norm_key = key.strip().casefold()
        if norm_key in RESERVED_CONFIRM_KEYS:
            continue
        if isinstance(item, bool) or isinstance(item, (int, float)):
            text: str | None = _MASKED_PARAMETER if norm_key in _SENSITIVE_PII_PARAMETER_KEYS else str(item)
        elif isinstance(item, str):
            if not item.strip():
                text = None
            elif (
                norm_key in _SAFE_OPERATIONAL_PARAMETER_KEYS
                and norm_key not in _SENSITIVE_PII_PARAMETER_KEYS
            ):
                text = _text(item, 200)
                if _too_long(item, 200):
                    truncated = True
            else:
                text = _MASKED_PARAMETER
        else:
            truncated = True
            continue
        if text is None:
            continue
        if len(summary) == _MAX_PARAMETER_SUMMARY:
            truncated = True
            break
        summary[key] = text
    return summary, truncated


def _too_long(value: object, maximum: int) -> bool:
    return isinstance(value, str) and len(value.strip()) > maximum


def _mapping(value: object) -> Mapping[str, Any] | None:
    return value if isinstance(value, Mapping) else None


def _sequence(value: object) -> Sequence[object]:
    return value if isinstance(value, list) else ()


def _shape(value: object, depth: int = 4) -> object:
    """Key names and container shapes only — never a value.

    What gets logged when a provider payload falls through as unsupported, so
    the next live call tells us which shape we do not handle yet. Strings,
    numbers and booleans collapse to their type name; lists to their length
    and first element's shape.
    """

    if depth <= 0:
        return "…"
    if isinstance(value, Mapping):
        return {str(key): _shape(item, depth - 1) for key, item in value.items()}
    if isinstance(value, list):
        return [len(value), _shape(value[0], depth - 1)] if value else []
    return type(value).__name__


def _log_unsupported(kind: str, payload: Mapping[str, Any]) -> None:
    _log.warning(
        "provider payload fell through as unsupported: kind=%s type=%r shape=%s",
        kind,
        payload.get("type"),
        json.dumps(_shape(payload), sort_keys=True),
    )


def _has_nonempty_unknown(value: Mapping[str, Any], allowed: frozenset[str]) -> bool:
    return any(key not in allowed and bool(item) for key, item in value.items())


def _truthy_non_list(value: object) -> bool:
    return bool(value) and not isinstance(value, list)


def _truthy_non_mapping(value: object) -> bool:
    return bool(value) and not isinstance(value, Mapping)


def _guidance_has_malformed_shape(value: Mapping[str, Any]) -> bool:
    if _truthy_non_mapping(value.get("instructionSource")):
        return True
    if _truthy_non_mapping(value.get("groundingMetadata")):
        return True
    if any(
        _truthy_non_list(value.get(key))
        for key in ("knowledgeSources", "sources", "suggestedQueriesAndAnswers")
    ):
        return True
    return any(
        bool(value.get(key)) and not isinstance(value.get(key), (list, Mapping))
        for key in ("toolCalls", "toolCallInfo")
    )


def _resource_name(value: object) -> str | None:
    if isinstance(value, str):
        return value
    if isinstance(value, Mapping):
        name = value.get("name")
        return name if isinstance(name, str) else None
    return None


def _validated_conversation(
    value: object,
    configuration: ProviderNormalizationConfiguration,
) -> str:
    name = _resource_name(value)
    match = _CONVERSATION.fullmatch(name) if name is not None else None
    if (
        match is None
        or match.group("project") != configuration.project_id
        or match.group("location") != configuration.location
    ):
        raise ProviderNormalizationError("INVALID_PROVIDER_RESOURCE")
    return cast(str, name)


def _validated_message(
    value: object,
    *,
    conversation_name: str,
    configuration: ProviderNormalizationConfiguration,
) -> str:
    name = _resource_name(value)
    match = _MESSAGE.fullmatch(name) if name is not None else None
    if (
        match is None
        or match.group("project") != configuration.project_id
        or match.group("location") != configuration.location
        or match.group("conversation") != conversation_name
    ):
        raise ProviderNormalizationError("INVALID_PROVIDER_RESOURCE")
    return cast(str, name)


def _combined_suggestion_results(payload: Mapping[str, Any]) -> list[object]:
    combined: list[object] = []
    for key in ("suggestionResults", "humanAgentSuggestionResults", "endUserSuggestionResults"):
        combined.extend(_sequence(payload.get(key)))
    return combined


def _latest_message_candidates(payload: Mapping[str, Any]) -> list[object]:
    candidates: list[object] = []
    if "latestMessage" in payload:
        candidates.append(payload["latestMessage"])
    message = _mapping(payload.get("newMessagePayload")) or _mapping(payload.get("message"))
    if message is not None and "name" in message:
        candidates.append(message["name"])
    for raw_result in _combined_suggestion_results(payload)[:_MAX_RESULTS]:
        result = _mapping(raw_result)
        if result is None:
            continue
        generated = _mapping(result.get("generateCompanionSuggestionsResponse"))
        if generated is not None and "latestMessage" in generated:
            candidates.append(generated["latestMessage"])
        for resp_key in ("generateSuggestionsResponse", "suggestSmartRepliesResponse"):
            other = _mapping(result.get(resp_key))
            if other is not None and bool(other.get("latestMessage")):
                candidates.append(other["latestMessage"])
    return candidates


def _correlation(
    payload: Mapping[str, Any],
    configuration: ProviderNormalizationConfiguration,
) -> ProviderCorrelationHints:
    conversation_name = _validated_conversation(payload.get("conversation"), configuration)
    messages = [
        _validated_message(
            candidate,
            conversation_name=conversation_name,
            configuration=configuration,
        )
        for candidate in _latest_message_candidates(payload)
    ]
    latest_message_name = messages[0] if messages else None
    if latest_message_name is not None and any(value != latest_message_name for value in messages[1:]):
        raise ProviderNormalizationError("PROVIDER_RESOURCE_CONFLICT")
    return ProviderCorrelationHints(
        conversation_hint=_digest("provider-conversation", conversation_name),
        message_hint=(
            _digest("provider-message", latest_message_name) if latest_message_name is not None else None
        ),
        provider_conversation_name=conversation_name,
        latest_message_name=latest_message_name,
    )


def _https_uri(value: object) -> str | None:
    candidate = _raw_text(value, 4_000)
    if candidate is None:
        return None
    if _PROVIDER_RESOURCE_IN_TEXT.search(candidate) is not None or any(
        character.isspace() or ord(character) < 32 for character in candidate
    ):
        return None
    try:
        parsed = urlsplit(candidate)
    except ValueError:
        return None
    if (
        parsed.scheme.lower() != "https"
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
    ):
        return None
    return candidate


def _confidence(*values: object) -> float | None:
    for value in values:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            continue
        numeric = float(value)
        if math.isfinite(numeric) and 0 <= numeric <= 1:
            return numeric
    return None


def _citations(reactive: Mapping[str, Any]) -> list[CitationPart]:
    metadata = _mapping(reactive.get("groundingMetadata")) or {}
    values: list[CitationPart] = []
    seen: set[tuple[str, str | None, str]] = set()
    for raw_chunk in _sequence(metadata.get("groundingChunks"))[:_MAX_COLLECTION_SCAN]:
        chunk = _mapping(raw_chunk)
        if chunk is None:
            continue
        web = _mapping(chunk.get("web"))
        source_kind: Literal["web", "document"] = "web" if web is not None else "document"
        source = web if web is not None else _mapping(chunk.get("retrievedContext"))
        if source is None:
            continue
        title = _text(source.get("title") or source.get("domain") or "Source", 500)
        if title is None:
            continue
        uri = _https_uri(source.get("uri"))
        snippet = _text(source.get("snippet") or source.get("text"), 8_000)
        key = (title, uri, source_kind)
        if key in seen:
            continue
        seen.add(key)
        values.append(CitationPart(title=title, uri=uri, snippet=snippet, source_kind=source_kind))
        if len(values) == _MAX_CITATIONS:
            break
    return values


def _snippets(source: Mapping[str, Any]) -> list[str]:
    values: list[str] = []
    for raw in _sequence(source.get("snippets"))[:20]:
        snippet = _text(raw, 8_000)
        if snippet is not None and snippet not in values:
            values.append(snippet)
    single = _text(
        source.get("snippet") or source.get("description") or source.get("knowledgeSnippet"),
        8_000,
    )
    if single is not None and single not in values:
        values.append(single)
    return values[:20]


def _knowledge_sources(guidance: Mapping[str, Any]) -> list[KnowledgeSourcePayload]:
    values: list[KnowledgeSourcePayload] = []
    seen: set[str] = set()
    for raw_source in _sequence(guidance.get("knowledgeSources") or guidance.get("sources"))[
        :_MAX_COLLECTION_SCAN
    ]:
        source = _mapping(raw_source)
        if source is None:
            continue
        # Native article fields ride the same entries as the generic
        # title/uri aliases; a URL with no title still yields a source
        # labelled "Article" (REQ 16).
        uri = _https_uri(source.get("knowledgeArticleUrl") or source.get("uri") or source.get("url"))
        title = _text(
            source.get("knowledgeArticleTitle")
            or source.get("title")
            or source.get("displayTitle")
            or ("Article" if uri is not None else None),
            500,
        )
        if title is None:
            continue
        item = KnowledgeSourcePayload(
            title=title,
            uri=uri,
            snippets=_snippets(source),
        )
        identity = json.dumps(item.model_dump(mode="json", by_alias=True), sort_keys=True)
        if identity in seen:
            continue
        seen.add(identity)
        values.append(item)
        if len(values) == 50:
            return values
    # The native panel renders article chips from proactive grounding
    # metadata; retain those references in the kit's existing source list
    # (REQ 17). Malformed chunks are ignored inside ``_citations``, so they
    # can never discard otherwise valid guidance.
    seen_pairs = {(source.title, source.uri) for source in values}
    for citation in _citations(guidance):
        pair = (citation.title, citation.uri)
        if pair in seen_pairs:
            continue
        seen_pairs.add(pair)
        values.append(
            KnowledgeSourcePayload(
                title=citation.title,
                uri=citation.uri,
                source_kind=citation.source_kind,
                snippets=[citation.snippet] if citation.snippet else [],
            )
        )
        if len(values) == 50:
            break
    return values[:50]


def _instruction_source(guidance: Mapping[str, Any]) -> InstructionSourcePayload | None:
    source = _mapping(guidance.get("instructionSource"))
    if source is None:
        return None
    playbook_name = _text(source.get("displayName") or source.get("title"), 500)
    condition = _text(source.get("condition"), 4_000)
    actions: list[str] = []
    for raw_action in _sequence(source.get("actions"))[:_MAX_COLLECTION_SCAN]:
        action = _mapping(raw_action)
        candidate = raw_action if isinstance(raw_action, str) else None
        if action is not None:
            candidate = action.get("description") or action.get("displayText") or action.get("text")
        text = _text(candidate, 4_000)
        if text is not None:
            actions.append(text)
        if len(actions) == 50:
            break
    reference = _raw_text(
        source.get("sourceIdentifier") or source.get("name") or source.get("id"),
        4_000,
    )
    rule_id = (
        _identity("instruction-source", {"reference": reference, "title": playbook_name})
        if reference is not None
        else None
    )
    if playbook_name is None and condition is None and not actions and rule_id is None:
        return None
    return InstructionSourcePayload(
        condition=condition,
        actions=actions,
        playbook_name=playbook_name,
        rule_id=rule_id,
    )


def _suggested_questions(guidance: Mapping[str, Any]) -> list[SuggestedQuestionPayload]:
    values: list[SuggestedQuestionPayload] = []
    for raw in _sequence(guidance.get("suggestedQueriesAndAnswers"))[:_MAX_COLLECTION_SCAN]:
        item = _mapping(raw)
        if item is None:
            continue
        suggested_query = _mapping(item.get("suggestedQuery")) or {}
        suggested_answer = _mapping(item.get("suggestedQueryAnswer")) or {}
        query = _text(
            item.get("query")
            or item.get("question")
            or item.get("queryText")
            or suggested_query.get("queryText"),
            4_000,
        )
        if query is None:
            continue
        answer = _text(
            item.get("answer")
            or item.get("response")
            or item.get("answerText")
            or suggested_answer.get("answerText"),
            8_000,
        )
        values.append(SuggestedQuestionPayload(query=query, answer=answer or ""))
        if len(values) == 50:
            break
    return values


def _extract_tool_outcome(result: Mapping[str, Any]) -> str | None:
    content = result.get("content", result.get("rawContent", result.get("raw_content")))
    if isinstance(content, str):
        if len(content) > 64_000:
            return None
        try:
            content = json.loads(content)
        except (ValueError, RecursionError):
            return None
    if isinstance(content, Mapping):
        outcome = content.get("status") or content.get("outcome")
        if isinstance(outcome, str):
            return outcome.strip().casefold()
    outcome = result.get("status") or result.get("outcome")
    if isinstance(outcome, str):
        return outcome.strip().casefold()
    return None


def _tool_executions(
    container: Mapping[str, Any],
    *,
    answer_records: dict[str, ToolGateRecord] | None = None,
    reviewable_tool_parameters: Mapping[str, tuple[str, ...]] | None = None,
    known_tool_outcomes: Mapping[str, tuple[str, ...]] | None = None,
    configuration: ProviderNormalizationConfiguration | None = None,
    provider_conversation_name: str | None = None,
) -> list[ToolExecutionRecordPayload]:
    raw_values = container.get("toolCalls") or container.get("toolCallInfo") or []
    if isinstance(raw_values, Mapping):
        raw_values = [raw_values]
    values: list[ToolExecutionRecordPayload] = []
    for raw in _sequence(raw_values)[:_MAX_COLLECTION_SCAN]:
        wrapper = _mapping(raw)
        if wrapper is None:
            continue
        info = _mapping(wrapper.get("toolCallInfo")) or wrapper
        tool_call = _mapping(info.get("toolCall")) or {}
        tool_result = _mapping(info.get("toolCallResult")) or {}
        if not tool_call and not tool_result:
            continue
        display_name = _text(
            tool_call.get("displayName") or tool_call.get("toolDisplayName"),
            500,
        )
        raw_action = _raw_text(tool_call.get("action") or tool_result.get("action"), 4_000)
        action = _text(raw_action.rsplit("/", 1)[-1], 200) if raw_action is not None else None
        raw_tool = _raw_text(tool_call.get("cesTool") or tool_result.get("cesTool"), 4_000)
        tool = _text(raw_tool.rsplit("/", 1)[-1], 200) if raw_tool is not None else None
        if display_name is None:
            display_name = action or tool or "Companion tool"
        raw_error = tool_result.get("error")
        has_error = ("error" in tool_result and raw_error is not None) or _json_result_failed(tool_result)
        raw_state = _text(tool_call.get("state"), 40)
        has_result = any(key in tool_result for key in ("content", "rawContent", "raw_content"))
        state: ToolExecutionState
        if has_error:
            state = "FAILED"
        elif has_result:
            state = "COMPLETED"
        elif raw_state is not None and raw_state.upper() in _TOOL_STATES:
            state = cast(ToolExecutionState, raw_state.upper())
        else:
            state = "TRIGGERED"
        # Identity = the provider's answerRecord when it attached one — the same
        # tool call gets attached to every guidance card it produced (identical
        # answerRecord, sometimes a shifted createTime/state per attachment), so
        # keying on answerRecord alone collapses those into one record instead of
        # one row per card. Only fall back to the field-derived digest when the
        # provider omitted answerRecord entirely.
        raw_answer_record = _raw_text(tool_call.get("answerRecord") or tool_result.get("answerRecord"), 4_000)
        identity = (
            _identity("tool-execution", {"answerRecord": raw_answer_record})
            if raw_answer_record is not None
            else _identity(
                "tool-execution",
                {
                    "createTime": tool_call.get("createTime") or tool_result.get("createTime"),
                    "displayName": display_name,
                    "tool": raw_tool,
                    "action": action,
                },
            )
        )
        is_valid_answer_record = False
        if raw_answer_record is not None:
            if configuration is not None:
                is_valid_answer_record = _is_valid_answer_record_for_conversation(
                    raw_answer_record,
                    project_id=configuration.project_id,
                    location=configuration.location,
                    provider_conversation_name=provider_conversation_name,
                )
            else:
                is_valid_answer_record = True

        parameters_outside_limits = False
        param_failure_reason: str | None = None
        parameters: dict[str, str] = {}
        if state == "NEEDS_CONFIRMATION":
            valid_params, param_err = _validate_proposal_parameters(tool_call.get("inputParameters"))
            if param_err is not None:
                state = "FAILED"
                has_error = True
                parameters_outside_limits = True
                param_failure_reason = f"Tool parameter limits exceeded: {param_err}."
                parameters = {}
            else:
                parameters = valid_params or {}
        else:
            parameters = _confirm_parameters(tool_call.get("inputParameters"))

        is_runnable = (
            configuration is None
            or (action is not None and action in configuration.runnable_actions)
        )
        if (
            answer_records is not None
            and raw_answer_record is not None
            and is_valid_answer_record
            and not parameters_outside_limits
            and (state != "NEEDS_CONFIRMATION" or is_runnable)
        ):
            answer_records[identity] = ToolGateRecord(
                answer_record=raw_answer_record,
                display_name=display_name,
                tool=tool or "",
                action=action or "",
                input_parameters=parameters,
                state=state,
            )
        parameter_summary, parameters_truncated = _parameter_summary(tool_call.get("inputParameters"))
        reviewable_keys = (reviewable_tool_parameters or {}).get(action or "", ())
        review_parameters = (
            {
                key: parameters[key]
                for key in reviewable_keys
                if key in parameters and _text(parameters[key], 200) == parameters[key]
            }
            if state == "NEEDS_CONFIRMATION"
            else {}
        )
        outcome = _extract_tool_outcome(tool_result)
        known_for_action = [
            k.casefold() for k in (known_tool_outcomes or {}).get(action or "", ())
        ]
        is_known_outcome = outcome is not None and outcome in known_for_action
        values.append(
            ToolExecutionRecordPayload(
                execution_id=identity,
                display_name=display_name,
                tool=tool or "",
                action=action or "",
                state=state,
                tool_description=_text(tool_call.get("toolDisplayDetails"), 4_000),
                parameter_summary=parameter_summary,
                review_parameters=review_parameters,
                result_preview=None,
                result_receipt=(
                    param_failure_reason
                    if parameters_outside_limits
                    else "The Companion tool did not return a result."
                    if has_error
                    else "Tool completed."
                    if state == "COMPLETED" and is_known_outcome
                    else None
                ),
                error=(
                    param_failure_reason
                    if parameters_outside_limits
                    else "The Companion tool did not return a result."
                    if has_error
                    else None
                ),
                retryable=False if parameters_outside_limits else (True if has_error else None),
                truncated=(
                    _too_long(tool_call.get("toolDisplayName"), 500)
                    or _too_long(tool_call.get("action") or tool_result.get("action"), 200)
                    or _too_long(tool_call.get("toolDisplayDetails"), 4_000)
                    or parameters_truncated
                ),
            )
        )
        if len(values) == _MAX_TOOL_EXECUTIONS:
            break
    return values


def _json_result_failed(result: Mapping[str, Any]) -> bool:
    """Read the bounded CES status envelope without exposing its contents."""
    content = result.get("content", result.get("rawContent", result.get("raw_content")))
    if isinstance(content, str):
        if len(content) > 64_000:
            return False
        try:
            content = json.loads(content)
        except (ValueError, RecursionError):
            return False
    if not isinstance(content, Mapping):
        return False
    status = content.get("status")
    return (
        isinstance(status, str) and status.upper() in {"ERROR", "FAILED", "CANCELLED", "CANCELED"}
    ) or any(
        isinstance(content.get(key), str) and bool(content[key].strip()) for key in ("error", "errorMessage")
    )


# Bounds mirror DialogflowClient.submit_suggestion_input's own validation so
# a record that persists here is one the CONFIRM call will accept.
_MAX_CONFIRM_PARAMETERS = MAX_BUSINESS_PARAMETERS
_MAX_CONFIRM_KEY = MAX_PARAMETER_KEY_LENGTH
_MAX_CONFIRM_VALUE = MAX_PARAMETER_VALUE_LENGTH


def _validate_proposal_parameters(value: Any) -> tuple[dict[str, str] | None, str | None]:
    """Validate proposal inputParameters against shared count and length limits.

    Returns (clean_parameters, None) on success, or (None, failure_reason)
    if the parameters cannot be replayed exactly within the shared limits.
    """
    mapping = _mapping(value)
    if mapping is None:
        return {}, None
    parameters: dict[str, str] = {}
    for key, raw in mapping.items():
        if not isinstance(key, str) or not 1 <= len(key) <= _MAX_CONFIRM_KEY:
            return None, f"parameter key {key!r} exceeds {_MAX_CONFIRM_KEY} characters or is invalid"
        if key.strip().casefold() in RESERVED_CONFIRM_KEYS:
            continue
        if isinstance(raw, bool):
            text = "true" if raw else "false"
        elif isinstance(raw, (int, float)) and not isinstance(raw, bool):
            text = str(raw)
        elif isinstance(raw, str):
            text = raw
        else:
            return None, f"parameter {key!r} has unsupported non-scalar value"
        if len(text) > _MAX_CONFIRM_VALUE:
            return None, f"parameter {key!r} value exceeds {_MAX_CONFIRM_VALUE} characters"
        parameters[key] = text

    if len(parameters) > _MAX_CONFIRM_PARAMETERS:
        return None, f"parameter count ({len(parameters)}) exceeds limit of {_MAX_CONFIRM_PARAMETERS}"
    return parameters, None


def _is_valid_answer_record_for_conversation(
    raw_answer_record: str,
    *,
    project_id: str,
    location: str,
    provider_conversation_name: str | None = None,
) -> bool:
    """Verify that an answer record resource name belongs to the expected project, location, and conversation."""
    prefix = f"projects/{project_id}/locations/{location}/"
    if not raw_answer_record.startswith(prefix):
        return False
    remainder = raw_answer_record[len(prefix):]
    if remainder.startswith("conversations/"):
        parts = remainder.split("/")
        if len(parts) != 4 or parts[2] != "answerRecords" or not parts[1] or not parts[3]:
            return False
        if provider_conversation_name is not None:
            expected_conv_id = provider_conversation_name.split("/")[-1]
            if parts[1] != expected_conv_id:
                return False
        return True
    elif remainder.startswith("answerRecords/"):
        parts = remainder.split("/")
        if len(parts) != 2 or not parts[1]:
            return False
        return True
    return False


def _confirm_parameters(value: Any) -> dict[str, str]:
    """Scalar inputParameters as strings, for the server-side CONFIRM echo.

    Nested values are dropped rather than serialized: the live tools take
    flat string arguments, and a JSON blob here would be a guess about the
    provider's contract.
    """
    mapping = _mapping(value)
    if mapping is None:
        return {}
    parameters: dict[str, str] = {}
    for key, raw in mapping.items():
        if not isinstance(key, str) or not 1 <= len(key) <= _MAX_CONFIRM_KEY:
            continue
        if key.strip().casefold() in RESERVED_CONFIRM_KEYS:
            continue
        if isinstance(raw, bool):
            text = "true" if raw else "false"
        elif isinstance(raw, (int, float)) and not isinstance(raw, bool):
            text = str(raw)
        elif isinstance(raw, str):
            text = raw
        else:
            continue
        if len(text) > _MAX_CONFIRM_VALUE:
            continue
        parameters[key] = text
        if len(parameters) == _MAX_CONFIRM_PARAMETERS:
            break
    return parameters


def _pending_gate(record: ToolExecutionRecordPayload) -> ConfirmationGatePayload:
    """The confirm card for one NEEDS_CONFIRMATION execution (REQ-C6).

    Carries only what the execution row already exposes to the browser — the
    server-projected parameter summary, never raw arguments (G2).
    """
    return ConfirmationGatePayload(
        id=record.execution_id,
        gate_id=record.execution_id,
        execution_id=record.execution_id,
        action_description=record.tool_description or record.display_name,
        parameter_summary=dict(record.parameter_summary),
        status="PENDING",
        timestamp=datetime.now(UTC),
    )


def _guidance_truncated(guidance: Mapping[str, Any]) -> bool:
    source = _mapping(guidance.get("instructionSource")) or {}
    collections = (
        (guidance.get("knowledgeSources") or guidance.get("sources"), 50),
        (source.get("actions"), 50),
        (guidance.get("suggestedQueriesAndAnswers"), 50),
        (guidance.get("toolCalls") or guidance.get("toolCallInfo"), 20),
        ((_mapping(guidance.get("groundingMetadata")) or {}).get("groundingChunks"), 50),
    )
    return any(
        (
            _too_long(guidance.get("displayTitle") or guidance.get("title"), 500),
            _too_long(source.get("displayName"), 500),
            _too_long(source.get("condition"), 4_000),
            _too_long(guidance.get("suggestedAction"), 8_000),
            _too_long(guidance.get("suggestedReply"), 4_000),
            any(isinstance(value, list) and len(value) > limit for value, limit in collections),
        )
    )


def _is_blank_tool_stub_guidance(item: ProactiveGuidanceEventPayload) -> bool:
    """True when a guidance card is an untitled tool-only stub with no human-visible text."""
    return (
        item.title == "Agent Assist guidance"
        and item.suggested_action is None
        and item.suggested_reply is None
        and item.instruction_source is None
        and not item.knowledge_sources
        and not item.suggested_questions
        and bool(item.tool_executions)
    )


def _coalesce_stub_guidances(
    batch: list[ProactiveGuidanceEventPayload],
) -> list[ProactiveGuidanceEventPayload]:
    """Filter blank tool-only stub guidances when a substantive card is present and attach their toolExecutions."""
    if len(batch) <= 1:
        return batch
    stubs = [item for item in batch if _is_blank_tool_stub_guidance(item)]
    substantive = [item for item in batch if not _is_blank_tool_stub_guidance(item)]
    if not stubs or not substantive:
        return batch
    stub_tools: list[ToolExecutionRecordPayload] = []
    for stub in stubs:
        stub_tools.extend(stub.tool_executions)
    first = substantive[0]
    seen_ids = {tool.execution_id for tool in first.tool_executions}
    merged_tools = list(first.tool_executions)
    for tool in stub_tools:
        if tool.execution_id not in seen_ids and len(merged_tools) < _MAX_TOOL_EXECUTIONS:
            seen_ids.add(tool.execution_id)
            merged_tools.append(tool)
    substantive[0] = first.model_copy(update={"tool_executions": merged_tools})
    return substantive


def _guidance(
    value: Mapping[str, Any],
    *,
    index: int,
    message_hint: str | None,
    answer_records: dict[str, ToolGateRecord] | None = None,
    reviewable_tool_parameters: Mapping[str, tuple[str, ...]] | None = None,
    known_tool_outcomes: Mapping[str, tuple[str, ...]] | None = None,
    configuration: ProviderNormalizationConfiguration | None = None,
    provider_conversation_name: str | None = None,
) -> ProactiveGuidanceEventPayload | None:
    instruction_source = _instruction_source(value)
    title = _text(
        value.get("displayTitle")
        or value.get("title")
        or (instruction_source.playbook_name if instruction_source is not None else None),
        500,
    )
    action = _text(value.get("suggestedAction"), 8_000)
    reply = _text(value.get("suggestedReply"), 4_000)
    knowledge = _knowledge_sources(value)
    questions = _suggested_questions(value)
    tools = _tool_executions(
        value,
        answer_records=answer_records,
        reviewable_tool_parameters=reviewable_tool_parameters,
        known_tool_outcomes=known_tool_outcomes,
        configuration=configuration,
        provider_conversation_name=provider_conversation_name,
    )
    if (
        title is None
        and action is None
        and reply is None
        and instruction_source is None
        and not knowledge
        and not questions
        and not tools
    ):
        return None
    display_title = title or "Agent Assist guidance"
    suggested_action = (
        SuggestedActionPayload(guideline=action, state="NOT_STARTED") if action is not None else None
    )
    suggested_reply = SuggestedReplyPayload(text=reply) if reply is not None else None
    semantic: dict[str, Any] = {
        "title": display_title,
        "suggestedAction": suggested_action.model_dump(mode="json", by_alias=True)
        if suggested_action is not None
        else None,
        "suggestedReply": suggested_reply.model_dump(mode="json", by_alias=True)
        if suggested_reply is not None
        else None,
        "instructionSource": instruction_source.model_dump(mode="json", by_alias=True)
        if instruction_source is not None
        else None,
        "knowledgeSources": [item.model_dump(mode="json", by_alias=True) for item in knowledge],
        "suggestedQuestions": [item.model_dump(mode="json", by_alias=True) for item in questions],
        "toolExecutions": [item.model_dump(mode="json", by_alias=True) for item in tools],
    }
    provider_delivery = (
        value.get("guidanceId")
        or value.get("id")
        or {
            "index": index,
            "instruction": (instruction_source.rule_id if instruction_source is not None else None),
        }
    )
    return ProactiveGuidanceEventPayload(
        guidance_id=_identity(
            "guidance-delivery",
            {"providerGuidanceId": provider_delivery, "latestMessage": message_hint},
        ),
        content_id=_identity("guidance-content", semantic),
        title=display_title,
        suggested_reply=suggested_reply,
        suggested_action=suggested_action,
        instruction_source=instruction_source,
        knowledge_sources=knowledge,
        suggested_questions=questions,
        tool_executions=tools,
    )


def _smart_replies(
    value: Mapping[str, Any],
    *,
    message_hint: str | None,
) -> SmartReplyEventPayload | None:
    replies: list[SmartReplyEntryPayload] = []
    for raw in _sequence(value.get("smartReplyAnswers"))[:_MAX_COLLECTION_SCAN]:
        item = _mapping(raw)
        if item is None:
            continue
        text = _text(item.get("reply") or item.get("text"), 4_000)
        if text is None:
            continue
        replies.append(
            SmartReplyEntryPayload(
                reply_id=_identity(
                    "smart-reply",
                    {"index": len(replies), "latestMessage": message_hint, "text": text},
                ),
                text=text,
                confidence=_confidence(item.get("confidence"), item.get("confidenceScore")),
            )
        )
        if len(replies) == 20:
            break
    return SmartReplyEventPayload(replies=replies) if replies else None


def _status(
    *,
    state: Literal["failed", "unsupported", "truncated"],
    code: str,
    message: str,
    stage: Literal["proactive", "reactive", "summary", "tool", "correlation"] = "proactive",
) -> EventAppend:
    return EventAppend(
        "companion.surface.upsert",
        CompanionStatusEventPayload(stage=stage, state=state, code=code, message=message),
    )


def _sentiment(message: Mapping[str, Any], message_hint: str) -> SentimentEventPayload | None:
    analysis = _mapping(message.get("sentimentAnalysis"))
    sentiment = _mapping(analysis.get("queryTextSentiment")) if analysis is not None else None
    if sentiment is None:
        return None
    score = sentiment.get("score")
    magnitude = sentiment.get("magnitude")
    if isinstance(score, bool) or not isinstance(score, (int, float)):
        return None
    numeric_score = float(score)
    if not math.isfinite(numeric_score) or not -1 <= numeric_score <= 1:
        return None
    numeric_magnitude: float | None = None
    if magnitude is not None:
        if isinstance(magnitude, bool) or not isinstance(magnitude, (int, float)):
            return None
        numeric_magnitude = float(magnitude)
        if not math.isfinite(numeric_magnitude) or numeric_magnitude < 0:
            return None
    label: Literal["POSITIVE", "NEUTRAL", "NEGATIVE"]
    if numeric_score <= -0.25:
        label = "NEGATIVE"
    elif numeric_score >= 0.25:
        label = "POSITIVE"
    else:
        label = "NEUTRAL"
    return SentimentEventPayload(
        message_id=message_hint,
        score=numeric_score,
        magnitude=numeric_magnitude,
        sentiment=label,
    )


def _normalize_conversation(
    event: DecodedProviderEvent | InternalBidiProviderDelivery,
    correlation: ProviderCorrelationHints,
) -> list[EventAppend]:
    payload = event.payload
    message = _mapping(payload.get("newMessagePayload")) or _mapping(payload.get("message"))
    if payload.get("type") == "NEW_MESSAGE" and message is not None and correlation.message_hint:
        sentiment = _sentiment(message, correlation.message_hint)
        return [EventAppend("companion.surface.upsert", sentiment)] if sentiment is not None else []
    if payload.get("type") in _LIFECYCLE_EVENT_TYPES:
        # A known lifecycle event with nothing to render is not "unsupported
        # content" — the Agent seat would otherwise see one grey notice per
        # conversation start/finish and per un-hinted message (UIM-65).
        return []
    if any(key != "conversation" for key in payload):
        _log_unsupported("conversation", payload)
        return [
            _status(
                state="unsupported",
                code="PROVIDER_SEMANTIC_UNSUPPORTED",
                message="Agent Assist returned content this console cannot display yet.",
            )
        ]
    return []


def _normalize_suggestion(
    event: DecodedProviderEvent | InternalBidiProviderDelivery,
    correlation: ProviderCorrelationHints,
    configuration: ProviderNormalizationConfiguration,
) -> tuple[list[EventAppend], dict[str, ToolGateRecord]]:
    payload = event.payload
    events: list[EventAppend] = []
    embedded_tools: list[ToolExecutionRecordPayload] = []
    # execution_id -> raw answerRecord, gathered alongside embedded_tools so the
    # kit gate (C6) can later resolve a tool_call_id it never saw the resource
    # name for. Internal only — never folded into an EventAppend payload.
    answer_records: dict[str, ToolGateRecord] = {}
    unsupported = False
    truncated = False
    if _has_nonempty_unknown(payload, _SUGGESTION_TOP_LEVEL_KEYS):
        unsupported = True
    if any(
        _truthy_non_list(payload.get(key))
        for key in (
            "suggestionResults",
            "humanAgentSuggestionResults",
            "endUserSuggestionResults",
            "generatorSuggestionAnswers",
        )
    ):
        unsupported = True

    summary = normalize_provider_summary(payload)
    if summary is not None:
        events.append(EventAppend("companion.surface.upsert", summary))
    for translation in normalize_provider_translations(payload, message_hint=correlation.message_hint):
        events.append(EventAppend("translation", translation))

    results = _combined_suggestion_results(payload)
    if len(results) > _MAX_RESULTS:
        truncated = True
    for raw_result in results[:_MAX_RESULTS]:
        result = _mapping(raw_result)
        if result is None:
            if raw_result:
                unsupported = True
            continue
        handled = False
        if result.get("error"):
            handled = True
            events.append(
                _status(
                    state="failed",
                    code="SUGGESTION_PROVIDER_ERROR",
                    message="Agent Assist could not produce a suggestion.",
                )
            )
        generated = _mapping(result.get("generateCompanionSuggestionsResponse"))
        if generated is not None:
            handled = True
            if _has_nonempty_unknown(generated, _GENERATED_KEYS):
                unsupported = True
            companion = _mapping(generated.get("companionSuggestion"))
            if companion is not None:
                known_companion_semantic = False
                reactive = _mapping(companion.get("reactiveResponse"))
                if reactive is not None:
                    known_companion_semantic = True
                    if _has_nonempty_unknown(reactive, _REACTIVE_KEYS):
                        unsupported = True
                    if _truthy_non_mapping(reactive.get("groundingMetadata")):
                        unsupported = True
                    answer = _text(reactive.get("response") or reactive.get("answer"), 16_000)
                    tools = _tool_executions(
                        reactive,
                        answer_records=answer_records,
                        reviewable_tool_parameters=configuration.reviewable_tool_parameters,
                        known_tool_outcomes=configuration.known_tool_outcomes,
                        configuration=configuration,
                        provider_conversation_name=correlation.provider_conversation_name,
                    )
                    if answer is not None:
                        parts: list[MessagePart] = [TextPart(text=answer), *_citations(reactive)]
                        message_id = _identity(
                            "companion-message",
                            {
                                "latestMessage": correlation.message_hint,
                                "parts": [part.model_dump(mode="json", by_alias=True) for part in parts],
                                "toolExecutions": [
                                    tool.model_dump(mode="json", by_alias=True) for tool in tools
                                ],
                            },
                        )
                        events.append(
                            EventAppend(
                                "message.upsert",
                                CompanionMessageEventPayload(
                                    message_id=message_id,
                                    parts=parts,
                                    operation_id=None,
                                    tool_executions=tools,
                                ),
                            )
                        )
                    embedded_tools.extend(tools)
                guidances = _sequence(companion.get("guidances"))
                if "guidances" in companion:
                    known_companion_semantic = True
                if _truthy_non_list(companion.get("guidances")):
                    unsupported = True
                if isinstance(companion.get("guidances"), list) and len(guidances) > _MAX_GUIDANCES:
                    truncated = True
                if "suggestedWorkflows" in companion or "suggested_workflows" in companion:
                    known_companion_semantic = True
                batch_guidances: list[ProactiveGuidanceEventPayload] = []
                for index, raw_guidance in enumerate(guidances[:_MAX_GUIDANCES]):
                    guidance = _mapping(raw_guidance)
                    if guidance is None:
                        if raw_guidance:
                            unsupported = True
                        continue
                    raw_wf_state = _mapping(
                        guidance.get("workflowState") or guidance.get("workflow_state")
                    )
                    wf_payload = (
                        _normalize_workflow_state(raw_wf_state)
                        if raw_wf_state is not None
                        else None
                    )
                    has_suggested_wfs = bool(
                        guidance.get("suggestedWorkflows") or guidance.get("suggested_workflows")
                    )
                    if wf_payload is not None:
                        events.append(
                            EventAppend(
                                "workflow.update",
                                WorkflowStateEventPayload(workflow=wf_payload),
                                visible_to=frozenset({"agent"}),
                            )
                        )
                    normalized = _guidance(
                        guidance,
                        index=index,
                        message_hint=correlation.message_hint,
                        answer_records=answer_records,
                        reviewable_tool_parameters=configuration.reviewable_tool_parameters,
                        known_tool_outcomes=configuration.known_tool_outcomes,
                        configuration=configuration,
                        provider_conversation_name=correlation.provider_conversation_name,
                    )
                    if normalized is None and wf_payload is None and not has_suggested_wfs:
                        unsupported = True
                        continue
                    if normalized is not None:
                        embedded_tools.extend(normalized.tool_executions)
                        batch_guidances.append(normalized)
                    truncated = truncated or _guidance_truncated(guidance)
                    if _has_nonempty_unknown(guidance, _GUIDANCE_KEYS):
                        unsupported = True
                    if _guidance_has_malformed_shape(guidance):
                        unsupported = True
                for merged_guidance in _coalesce_stub_guidances(batch_guidances):
                    events.append(EventAppend("companion.surface.upsert", merged_guidance))
                companion_tools = _tool_executions(
                    companion,
                    answer_records=answer_records,
                    reviewable_tool_parameters=configuration.reviewable_tool_parameters,
                    known_tool_outcomes=configuration.known_tool_outcomes,
                    configuration=configuration,
                    provider_conversation_name=correlation.provider_conversation_name,
                )
                if companion_tools:
                    known_companion_semantic = True
                    embedded_tools.extend(companion_tools)
                if companion and (
                    not known_companion_semantic or _has_nonempty_unknown(companion, _COMPANION_KEYS)
                ):
                    unsupported = True
            elif generated.get("companionSuggestion"):
                unsupported = True
        generated_answers = _mapping(result.get("generateSuggestionsResponse"))
        if generated_answers is not None:
            # A generator's answers (summarization, translation, and friends)
            # arrive per result on the live feed, not only at the top level.
            # Whatever normalize_provider_summary/translations does not recognise
            # is a generator this console has no surface for — known, so not "unsupported".
            handled = True
            generated_summary = normalize_provider_summary(generated_answers)
            if generated_summary is not None:
                events.append(EventAppend("companion.surface.upsert", generated_summary))
            for translation in normalize_provider_translations(
                generated_answers, message_hint=correlation.message_hint
            ):
                events.append(EventAppend("translation", translation))
        smart = _mapping(result.get("suggestSmartRepliesResponse"))
        if smart is not None:
            handled = True
            replies = _smart_replies(smart, message_hint=correlation.message_hint)
            if replies is not None:
                events.append(EventAppend("companion.surface.upsert", replies))
            if isinstance(smart.get("smartReplyAnswers"), list) and len(smart["smartReplyAnswers"]) > 20:
                truncated = True
            if _has_nonempty_unknown(smart, _SMART_REPLY_KEYS):
                unsupported = True
            if _truthy_non_list(smart.get("smartReplyAnswers")):
                unsupported = True
        if _has_nonempty_unknown(result, _RESULT_KEYS):
            unsupported = True
        if not handled and result:
            unsupported = True

    latest_tools: dict[str, ToolExecutionRecordPayload] = {}
    for record in embedded_tools:
        latest_tools[record.execution_id] = record
    events.extend(
        EventAppend(
            "tool.execution",
            ToolExecutionEventPayload(execution=record.model_copy(update={"result_preview": None})),
        )
        for record in latest_tools.values()
    )
    # REQ-C6: a NEEDS_CONFIRMATION tool call is the provider asking the agent
    # to approve it. The native panel renders its confirm card from
    # `gate.pending`, not from the execution row, so emit one per pending
    # execution. Keyed by the execution id: `/kit/gate` resolves that to the
    # provider answer record server-side, and the kit reducer clears the gate
    # when the same execution later completes.
    events.extend(
        EventAppend("gate.pending", GatePendingEventPayload(gate=_pending_gate(record)))
        for record in latest_tools.values()
        if record.state == "NEEDS_CONFIRMATION"
        and record.action in configuration.runnable_actions
        and record.execution_id in answer_records
    )
    if unsupported:
        _log_unsupported("suggestion", payload)
        events.append(
            _status(
                state="unsupported",
                code="PROVIDER_SEMANTIC_UNSUPPORTED",
                message="Agent Assist returned content this console cannot display yet.",
            )
        )
    if truncated:
        events.append(
            _status(
                state="truncated",
                code="PROVIDER_CONTENT_TRUNCATED",
                message="Some Agent Assist content was shortened to fit the cockpit.",
            )
        )
    return events, answer_records


def provider_suggestion_results_report_error(results: Sequence[object]) -> bool:
    """True when bounded suggestion results carry an error and no reactive answer.

    The same rule governs the pushed path (``_correlated_events`` fails the
    correlated operation only when a failed status arrives without an answer)
    and the inline analyze response the Kit reads, so both ends of one
    delivery report the same outcome. An error result paired with a real
    reactive answer does not fail the inquiry — the pushed copy still renders.
    """

    failed = False
    answered = False
    for raw_result in results[:_MAX_RESULTS]:
        result = _mapping(raw_result)
        if result is None:
            continue
        if result.get("error"):
            failed = True
            continue
        generated = _mapping(result.get("generateCompanionSuggestionsResponse"))
        companion = _mapping(generated.get("companionSuggestion")) if generated is not None else None
        reactive = _mapping(companion.get("reactiveResponse")) if companion is not None else None
        if reactive is not None and _text(reactive.get("response") or reactive.get("answer"), 16_000) is not None:
            answered = True
    return failed and not answered


def normalize_provider_delivery(
    event: DecodedProviderEvent | InternalBidiProviderDelivery,
    configuration: ProviderNormalizationConfiguration,
) -> ProviderNormalizationResult:
    """Return safe ordered appends and internal correlation for one delivery."""

    correlation = _correlation(event.payload, configuration)
    if event.kind == "conversation":
        events = _normalize_conversation(event, correlation)
        answer_records: dict[str, ToolGateRecord] = {}
    else:
        events, answer_records = _normalize_suggestion(event, correlation, configuration)
    if answer_records:
        correlation = replace(correlation, tool_answer_records=answer_records)
    if len(events) > _MAX_EVENTS:
        events = [
            *events[: _MAX_EVENTS - 1],
            _status(
                state="truncated",
                code="PROVIDER_CONTENT_TRUNCATED",
                message="Some Agent Assist content was shortened to fit the cockpit.",
            ),
        ]
    pending = tuple(events)
    return ProviderNormalizationResult(
        outcome="events" if pending else "no_op",
        correlation=correlation,
        events=pending,
    )


__all__ = [
    "ProviderCorrelationHints",
    "ProviderNormalizationConfiguration",
    "ProviderNormalizationError",
    "ProviderNormalizationResult",
    "RESERVED_CONFIRM_KEYS",
    "ToolGateRecord",
    "normalize_provider_delivery",
    "normalize_provider_summary",
    "normalize_provider_translations",
    "provider_suggestion_results_report_error",
]
