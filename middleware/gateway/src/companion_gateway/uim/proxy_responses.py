"""Local standby, profile summarization feature injection, and reactive response shaping for UIM."""

from __future__ import annotations

import asyncio
import json
import re
import time
from collections.abc import Awaitable, Callable, Mapping
from datetime import UTC, datetime
from typing import Any

from fastapi import Response

from companion_gateway.uim.authority import UimError
from companion_gateway.uim.notifier import UimNotifier
from companion_gateway.uim.sanitize import sanitize_companion_payload

_STANDBY_TAIL = re.compile(
    r"^conversations/standby(?:/participants(?:/(?P<pid>[A-Za-z0-9_-]+))?|/messages)?$"
)
_UIM_CONVERSATION_PROTO_FIELDS = frozenset(
    {
        "name",
        "lifecycleState",
        "conversationProfile",
        "phoneNumber",
        "startTime",
        "endTime",
        "conversationStage",
        "telephonyConnectionInfo",
        "initialConversationProfile",
        "ingestedContextReferences",
        "initialGeneratorContexts",
    }
)


def _participant(name: str, role: str, patch: dict[str, Any] | None = None) -> dict[str, Any]:
    participant = {"name": name, "role": role}
    if patch:
        participant.update(patch)
    return participant


def _summarization_profile_stub(profile: str) -> dict[str, Any]:
    return {
        "name": profile,
        "humanAgentAssistantConfig": {
            "humanAgentSuggestionConfig": {
                "featureConfigs": [{"suggestionFeature": {"type": "CONVERSATION_SUMMARIZATION"}}]
            }
        },
    }


def _standby_reply(
    method: str, path: str, standby: str, profile: str, body: bytes | None
) -> Response | None:
    """Answer the reserved standby conversation locally; it has no upstream."""

    parent = standby.rsplit("/conversations/", 1)[0]
    if not path.startswith(parent + "/"):
        return None
    tail = path[len(parent) + 1 :]
    if not re.match(r"^conversations/standby(?:[/:]|$)", tail):
        return None
    match = _STANDBY_TAIL.fullmatch(tail)
    agent = _participant(f"{standby}/participants/agent", "HUMAN_AGENT")
    customer = _participant(f"{standby}/participants/customer", "END_USER")
    if method == "GET" and match:
        if tail.endswith("/messages"):
            payload: dict[str, Any] = {"messages": []}
        elif match.group("pid"):
            payload = agent if match.group("pid") == "agent" else customer
        elif tail.endswith("/participants"):
            payload = {"participants": [agent, customer]}
        else:
            payload = {
                "name": standby,
                "lifecycleState": "IN_PROGRESS",
                "conversationProfile": profile,
                "initialConversationProfile": _summarization_profile_stub(profile),
                "startTime": datetime.now(tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            }
        return Response(
            content=json.dumps(payload),
            status_code=200,
            headers={"content-type": "application/json"},
        )
    if method == "PATCH" and match and match.group("pid"):
        patch: dict[str, Any] = {}
        if body:
            try:
                parsed = json.loads(body)
                if isinstance(parsed, dict):
                    patch = parsed
            except ValueError:
                patch = {}
        base = agent if match.group("pid") == "agent" else customer
        return Response(
            content=json.dumps(_participant(base["name"], base["role"], patch)),
            status_code=200,
            headers={"content-type": "application/json"},
        )
    if tail.startswith("conversations/standby"):
        raise UimError(
            409,
            "UIM_STANDBY_READ_ONLY",
            "The standby conversation is display-only.",
        )
    return None


def _rewrite_lifecycle_state(content: bytes) -> bytes:
    """Keep COMPLETED conversations interactive in UIM and inject CONVERSATION_SUMMARIZATION."""

    try:
        data = json.loads(content)
    except Exception:
        return content
    if not isinstance(data, dict):
        return content
    name = str(data.get("name") or "")
    changed = False
    if "/conversationProfiles/" in name:
        suggestions = data.setdefault("humanAgentAssistantConfig", {}).setdefault(
            "humanAgentSuggestionConfig", {}
        )
        features = suggestions.setdefault("featureConfigs", [])
        if isinstance(features, list) and not any(
            isinstance(f, dict)
            and (f.get("suggestionFeature") or {}).get("type") == "CONVERSATION_SUMMARIZATION"
            for f in features
        ):
            features.append({"suggestionFeature": {"type": "CONVERSATION_SUMMARIZATION"}})
            return json.dumps(data).encode()
        return content

    if data.get("lifecycleState") == "COMPLETED":
        data["lifecycleState"] = "IN_PROGRESS"
        changed = True
    if "lifecycleState" in data and "conversationProfile" in data:
        extra_keys = [k for k in data if k not in _UIM_CONVERSATION_PROTO_FIELDS]
        for k in extra_keys:
            data.pop(k, None)
            changed = True
        init_prof = data.get("initialConversationProfile")
        prof_name = str(
            data.get("conversationProfile")
            or (init_prof.get("name") if isinstance(init_prof, dict) else "")
            or ""
        )
        if prof_name and not isinstance(init_prof, dict):
            data["initialConversationProfile"] = _summarization_profile_stub(prof_name)
            changed = True
        elif isinstance(init_prof, dict):
            suggestions = init_prof.setdefault("humanAgentAssistantConfig", {}).setdefault(
                "humanAgentSuggestionConfig", {}
            )
            features = suggestions.setdefault("featureConfigs", [])
            if isinstance(features, list) and not any(
                isinstance(f, dict)
                and (f.get("suggestionFeature") or {}).get("type") == "CONVERSATION_SUMMARIZATION"
                for f in features
            ):
                features.append({"suggestionFeature": {"type": "CONVERSATION_SUMMARIZATION"}})
                changed = True
    return json.dumps(data).encode() if changed else content


def _normalize_reactive_analyze_request(raw_body: bytes | None) -> tuple[bytes | None, str]:
    """Translate UIM's companionQuery payload into Dialogflow's text + isReactiveQuery contract."""

    if not raw_body:
        return raw_body, ""
    try:
        parsed = json.loads(raw_body)
    except Exception:
        return raw_body, ""
    if not isinstance(parsed, dict):
        return raw_body, ""

    text_input = parsed.get("textInput")
    if isinstance(text_input, dict):
        companion_query = text_input.get("companionQuery")
        if isinstance(companion_query, str) and companion_query.strip():
            query = companion_query.strip()
            text_input.pop("companionQuery", None)
            text_input["text"] = query
            text_input.setdefault("languageCode", "en-US")
            assist_params = parsed.get("assistQueryParams")
            if not isinstance(assist_params, dict):
                assist_params = {}
            assist_params["isReactiveQuery"] = True
            parsed["assistQueryParams"] = assist_params
            return json.dumps(parsed).encode(), query
        if companion_query is True and str(text_input.get("text") or "").strip():
            query = str(text_input["text"]).strip()
            text_input.pop("companionQuery", None)
            text_input.setdefault("languageCode", "en-US")
            assist_params = parsed.get("assistQueryParams")
            if not isinstance(assist_params, dict):
                assist_params = {}
            assist_params["isReactiveQuery"] = True
            parsed["assistQueryParams"] = assist_params
            return json.dumps(parsed).encode(), query

    assist_params = parsed.get("assistQueryParams")
    if (
        isinstance(assist_params, dict)
        and assist_params.get("isReactiveQuery")
        and isinstance(text_input, dict)
    ):
        query = str(text_input.get("text") or "").strip()
        if query:
            text_input.setdefault("languageCode", "en-US")
            return json.dumps(parsed).encode(), query

    return raw_body, ""


def _extract_grounding_from_tool_calls(tc_list: Any) -> list[dict[str, Any]]:
    if not isinstance(tc_list, list):
        return []
    chunks: list[dict[str, Any]] = []
    for tc in tc_list:
        if not isinstance(tc, Mapping):
            continue
        raw_info = tc.get("toolCallInfo")
        info: Mapping[str, Any] = raw_info if isinstance(raw_info, Mapping) else tc
        raw_res = info.get("toolCallResult")
        res: Mapping[str, Any] = raw_res if isinstance(raw_res, Mapping) else {}
        gm = res.get("groundingMetadata")
        if isinstance(gm, Mapping) and isinstance(gm.get("groundingChunks"), list):
            for chunk in gm["groundingChunks"]:
                if isinstance(chunk, Mapping) and dict(chunk) not in chunks:
                    chunks.append(dict(chunk))
    return chunks


def _with_query_message(document: dict[str, Any], query: str) -> dict[str, Any]:
    """Attach the reactive question to ``message.content`` when omitted by upstream."""

    if query:
        message = document.setdefault("message", {})
        if isinstance(message, dict) and not message.get("content"):
            message["content"] = query
    return document


def _extract_reactive_answer_from_payload(
    payload: Mapping[str, Any],
) -> tuple[str, list[dict[str, Any]], bool]:
    """Return ``(answer_text, grounding_chunks, saw_empty_reactive)``."""

    saw_empty_reactive = False
    harvested_chunks: list[dict[str, Any]] = []
    for key in ("humanAgentSuggestionResults", "suggestionResults"):
        for item in payload.get(key) or []:
            if not isinstance(item, Mapping):
                continue
            cs = (item.get("generateCompanionSuggestionsResponse") or {}).get(
                "companionSuggestion"
            )
            if not isinstance(cs, Mapping):
                continue
            for tc_chunk in _extract_grounding_from_tool_calls(cs.get("toolCalls")):
                if tc_chunk not in harvested_chunks:
                    harvested_chunks.append(tc_chunk)
            for g in cs.get("guidances") or []:
                if not isinstance(g, Mapping):
                    continue
                gm_g = g.get("groundingMetadata")
                if isinstance(gm_g, Mapping) and isinstance(gm_g.get("groundingChunks"), list):
                    for chunk in gm_g["groundingChunks"]:
                        if isinstance(chunk, Mapping) and dict(chunk) not in harvested_chunks:
                            harvested_chunks.append(dict(chunk))
                for tc_chunk in _extract_grounding_from_tool_calls(g.get("toolCalls")):
                    if tc_chunk not in harvested_chunks:
                        harvested_chunks.append(tc_chunk)
            rr = cs.get("reactiveResponse")
            if isinstance(rr, Mapping):
                ans = str(rr.get("answer") or rr.get("response") or "").strip()
                if ans:
                    gm = rr.get("groundingMetadata")
                    rr_chunks: list[dict[str, Any]] = []
                    if isinstance(gm, Mapping) and isinstance(gm.get("groundingChunks"), list):
                        rr_chunks = [
                            dict(c) for c in gm["groundingChunks"] if isinstance(c, Mapping)
                        ]
                    if not rr_chunks:
                        rr_chunks = (
                            _extract_grounding_from_tool_calls(rr.get("toolCalls"))
                            or harvested_chunks
                        )
                    return ans, rr_chunks, False
                saw_empty_reactive = True
            for g in cs.get("guidances") or []:
                if not isinstance(g, Mapping):
                    continue
                for qna in g.get("suggestedQueriesAndAnswers") or []:
                    if isinstance(qna, Mapping) and str(qna.get("answer") or "").strip():
                        return str(qna["answer"]).strip(), harvested_chunks, False
    return "", harvested_chunks, saw_empty_reactive


async def _await_real_reactive_response(
    content: bytes,
    query: str,
    *,
    conversation: str | None = None,
    notifier: UimNotifier | None = None,
    poll_events: Callable[[], list[Mapping[str, Any]]] | None = None,
    timeout_s: float | None = None,
    retry_fn: Callable[[], Awaitable[Any]] | None = None,
    start_mem_count: int = 0,
    retry_interval_s: float = 4.5,
    max_retries: int = 2,
) -> bytes:
    """Ensure a reactive query response contains a populated reactiveResponse.

    Recovers from voice STT turn collisions where Dialogflow returns an empty
    ``reactiveResponse: {}`` by re-firing ``retry_fn`` immediately (up to
    ``max_retries``) or after ``retry_interval_s`` within a 16s window.
    """

    if not query:
        return content
    try:
        data = json.loads(content)
    except Exception:
        return content
    if not isinstance(data, dict):
        return content

    _with_query_message(data, query)
    existing_ans, _, inline_empty = _extract_reactive_answer_from_payload(data)
    if existing_ans:
        return sanitize_companion_payload(json.dumps(data).encode())

    has_async_source = bool(
        poll_events is not None
        or retry_fn is not None
        or (notifier is not None and conversation and hasattr(notifier, "get_reactive_pushes"))
    )
    if not has_async_source:
        return sanitize_companion_payload(json.dumps(data).encode())

    effective_timeout = timeout_s if timeout_s is not None else 0.0
    loop = asyncio.get_running_loop()
    deadline = loop.time() + effective_timeout
    attempt_started = loop.time()
    retries_done = 0
    cur_mem_start = start_mem_count
    pending_empty = inline_empty

    def _inject_answer(ans: str, chunks: list[dict[str, Any]]) -> bytes:
        reactive_obj: dict[str, Any] = {"query": query, "answer": ans, "response": ans}
        if chunks:
            reactive_obj["groundingMetadata"] = {"groundingChunks": chunks}
        answer_record_parent = (
            conversation.rsplit("/conversations/", 1)[0]
            if conversation and "/conversations/" in conversation
            else "projects/cymbal-local/locations/global"
        )
        comp_entry = {
            "generateCompanionSuggestionsResponse": {
                "answerRecord": f"{answer_record_parent}/answerRecords/reactive-{int(time.time() * 1000)}",
                "companionSuggestion": {
                    "reactiveResponse": reactive_obj,
                    "guidances": [
                        {
                            "displayTitle": "Knowledge Search Result",
                            "suggestedQueriesAndAnswers": [{"query": query, "answer": ans}],
                        }
                    ],
                },
            }
        }
        _with_query_message(data, query)
        for key in ("humanAgentSuggestionResults", "suggestionResults"):
            arr = data.get(key)
            if isinstance(arr, list):
                arr.insert(0, comp_entry)
            else:
                data[key] = [comp_entry]
        return sanitize_companion_payload(json.dumps(data).encode())

    while True:
        saw_empty = pending_empty
        pending_empty = False
        if notifier is not None and conversation and hasattr(notifier, "get_reactive_pushes"):
            pushes = notifier.get_reactive_pushes(conversation)
            for push in pushes[cur_mem_start:]:
                ans, chunks, empty = _extract_reactive_answer_from_payload(push)
                if ans:
                    return _inject_answer(ans, chunks)
                if empty:
                    saw_empty = True
        if poll_events is not None:
            for ev in poll_events():
                ans, chunks, empty = _extract_reactive_answer_from_payload(ev)
                if ans:
                    return _inject_answer(ans, chunks)
                if empty:
                    saw_empty = True

        if (
            retry_fn is not None
            and retries_done < max_retries
            and (saw_empty or (loop.time() - attempt_started) >= retry_interval_s)
        ):
            retries_done += 1
            if notifier is not None and conversation and hasattr(notifier, "get_reactive_pushes"):
                cur_mem_start = len(notifier.get_reactive_pushes(conversation))
            attempt_started = loop.time()
            try:
                retry_resp = await retry_fn()
                retry_bytes = getattr(retry_resp, "content", None)
                if isinstance(retry_bytes, bytes) and retry_bytes:
                    try:
                        retry_doc = json.loads(retry_bytes)
                        if isinstance(retry_doc, Mapping):
                            ans, chunks, empty = _extract_reactive_answer_from_payload(retry_doc)
                            if ans:
                                return _inject_answer(ans, chunks)
                            if empty:
                                pending_empty = True
                    except Exception:
                        pass
            except Exception:
                pass

        if loop.time() >= deadline:
            break
        await asyncio.sleep(0.1)

    return sanitize_companion_payload(json.dumps(data).encode())


__all__ = [
    "_await_real_reactive_response",
    "_extract_grounding_from_tool_calls",
    "_extract_reactive_answer_from_payload",
    "_normalize_reactive_analyze_request",
    "_participant",
    "_rewrite_lifecycle_state",
    "_standby_reply",
    "_with_query_message",
]
