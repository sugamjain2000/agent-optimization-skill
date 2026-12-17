"""Allow-listed Dialogflow v2beta1 proxy for the UI module connector.

Mirrors the route table in Google's ui-connector main.py. Every forwarded path
must sit under the bound conversation's project/location; conversation-scoped
paths must name that conversation. The service-account bearer is attached
server-side — the browser session only authorizes the call, never carries
provider credentials. The reserved standby conversation is answered locally
and never reaches Dialogflow.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from collections.abc import Awaitable, Callable
from typing import Any, Protocol

import httpx
from fastapi import APIRouter, Request, Response
from starlette.requests import ClientDisconnect

from companion_gateway.provider.auth import AdcTokenSource
from companion_gateway.runtime.store import StoredEventRecord
from companion_gateway.uim.authority import UimError, UimRoute, UimSessionAuthority
from companion_gateway.uim.notifier import UimNotifier, standby_conversation
from companion_gateway.uim.proxy_responses import (
    _await_real_reactive_response,
    _extract_grounding_from_tool_calls,
    _normalize_reactive_analyze_request,
    _participant,
    _rewrite_lifecycle_state,
    _standby_reply,
    _with_query_message,
)
from companion_gateway.uim.reactive_grpc import (
    ReactiveStreamFn,
    collect_reactive_suggestion_envelope,
)
from companion_gateway.uim.sanitize import sanitize_companion_payload

LOG = logging.getLogger(__name__)

_CONVERSATION_TAIL = re.compile(
    r"^conversations/(?P<cid>[A-Za-z0-9_-]+)/participants/[A-Za-z0-9_-]+:analyzeContent$"
    r"|^conversations/(?P<cid2>[A-Za-z0-9_-]+)/suggestions:[a-zA-Z]+$"
    r"|^conversations/(?P<cid3>[A-Za-z0-9_-]+):complete$"
    r"|^conversations/(?P<cid4>[A-Za-z0-9_-]+)/answerRecords/[A-Za-z0-9_-]+$"
    r"|^conversations/(?P<cid5>[A-Za-z0-9_-]+)/participants/[A-Za-z0-9_-]+/suggestions:[a-zA-Z]+$"
)
_CONVERSATION_FREE = re.compile(
    r"^answerRecords/[A-Za-z0-9_-]+$"
    r"|^suggestions:[a-zA-Z]+$"
    r"|^statelessSuggestion:[a-zA-Z]+$"
)
_PARTICIPANT_PATCH = re.compile(
    r"^conversations/(?P<cid>[A-Za-z0-9_-]+)/participants/[A-Za-z0-9_-]+$"
)
_CONVERSATION_READ = re.compile(
    r"^conversations/(?P<cid>[A-Za-z0-9_-]+)"
    r"(?:/participants(?:/[A-Za-z0-9_-]+)?|/messages)?$"
)
_PROFILE_READ = re.compile(r"^conversationProfiles/(?P<pid>[A-Za-z0-9_-]+)$")
_LOCAL_ANSWER_RECORD_TOKENS = (
    "workflow",
    "tool",
    "local",
    "harness",
    "fixture",
    "scripted",
    "replay",
)
_COMPLETED_CONVERSATION_MARKERS = (
    "completed",
    "not in progress",
    "closed",
    "failed_precondition",
    "finished",
)

RequestFn = Callable[[str, str, dict[str, str], bytes | None], Awaitable[httpx.Response]]
ConversationLookup = Callable[[], str | None]
PublishEvent = Callable[[StoredEventRecord], None]
BidiSuggestionSender = Callable[[str, dict[str, Any]], Awaitable[bool]]


class UimTokenSource(Protocol):
    """ADC bearer source; ``AdcTokenSource`` satisfies it in production."""

    async def token(self) -> str: ...


async def _default_request(
    method: str, url: str, headers: dict[str, str], body: bytes | None
) -> httpx.Response:
    async with httpx.AsyncClient(timeout=45) as client:
        return await client.request(method, url, headers=headers, content=body)


def _allowed(method: str, path: str, conversation: str, profile: str) -> bool:
    match = re.fullmatch(
        r"projects/([a-z0-9-]+)/locations/([a-z0-9-]+)/conversations/([A-Za-z0-9_-]+)",
        conversation,
    )
    if not match:
        return False
    prefix = f"projects/{match.group(1)}/locations/{match.group(2)}/"
    if not path.startswith(prefix):
        return False
    tail = path[len(prefix) :]
    conv = _CONVERSATION_TAIL.fullmatch(tail)
    if conv:
        cid = (
            conv.group("cid")
            or conv.group("cid2")
            or conv.group("cid3")
            or conv.group("cid4")
            or conv.group("cid5")
        )
        if conv.group("cid4"):
            return method in {"GET", "POST", "PATCH"} and cid == match.group(3)
        return method in {"POST", "PATCH"} and cid == match.group(3)
    patch = _PARTICIPANT_PATCH.fullmatch(tail)
    if patch and method == "PATCH":
        return patch.group("cid") == match.group(3)
    read = _CONVERSATION_READ.fullmatch(tail)
    if read:
        return method == "GET" and read.group("cid") == match.group(3)
    prof = _PROFILE_READ.fullmatch(tail)
    if prof:
        return method == "GET" and f"{prefix}conversationProfiles/{prof.group('pid')}" == profile
    if _CONVERSATION_FREE.fullmatch(tail):
        if tail.startswith("answerRecords/"):
            return method in {"GET", "POST", "PATCH"}
        return method in {"POST", "PATCH"}
    return False


def _host(location: str) -> str:
    return (
        "dialogflow.googleapis.com"
        if location == "global"
        else f"{location}-dialogflow.googleapis.com"
    )


def _answer_record_response(path: str) -> Response:
    return Response(
        content=json.dumps({"name": path}),
        status_code=200,
        headers={"content-type": "application/json"},
    )


def _stamp_suggestion_input_session(
    raw_body: bytes | None, conversation: str
) -> tuple[bytes | None, dict[str, Any] | None]:
    """Stamp ``X-CES-Session-Id`` on ``suggestionInput`` and return ``(body, suggestion_input)``."""

    if not raw_body:
        return raw_body, None
    try:
        parsed = json.loads(raw_body)
    except (ValueError, TypeError):
        return raw_body, None
    if not isinstance(parsed, dict):
        return raw_body, None
    sugg_in = parsed.get("suggestionInput")
    if not isinstance(sugg_in, dict):
        return raw_body, None
    action = str(sugg_in.get("action") or "").upper()
    if action in {"CONFIRM", "REVISE"}:
        params = sugg_in.get("parameters")
        if not isinstance(params, dict):
            params = {}
        params.setdefault("X-CES-Session-Id", conversation)
        sugg_in["parameters"] = params
        parsed["suggestionInput"] = sugg_in
        return json.dumps(parsed).encode(), dict(sugg_in)
    if action:
        return raw_body, dict(sugg_in)
    return raw_body, None


async def _wrapup_analyze_content(
    send: RequestFn,
    *,
    location: str,
    headers: dict[str, str],
    body: bytes | None,
    conversation: str,
    profile: str,
    wrapup_cache: dict[str, str],
) -> Response | None:
    """Fulfill a post-call wrap-up ``:analyzeContent`` ask via a ``<cid>-wrapup`` helper conversation."""

    if not profile or "/conversationProfiles/" not in profile:
        return None
    try:
        parent = profile.rsplit("/conversationProfiles/", 1)[0]
        wrapup_cid = f"{conversation.rsplit('/', 1)[-1]}-wrapup"
        wrapup_conv = f"{parent}/conversations/{wrapup_cid}"
        agent_part = wrapup_cache.get(conversation)
        retry_res: httpx.Response | None = None

        if agent_part:
            retry_res = await send(
                "POST",
                f"https://{_host(location)}/v2beta1/{agent_part}:analyzeContent",
                headers,
                body or None,
            )
            if retry_res.status_code == 404:
                wrapup_cache.pop(conversation, None)
                agent_part = None
                retry_res = None

        if not agent_part:
            await send(
                "POST",
                f"https://{_host(location)}/v2beta1/{parent}/conversations?conversationId={wrapup_cid}",
                headers,
                json.dumps({"conversationProfile": profile}).encode(),
            )
            parts_res = await send(
                "GET",
                f"https://{_host(location)}/v2beta1/{wrapup_conv}/participants",
                headers,
                None,
            )
            parts_data = parts_res.json() if parts_res.status_code == 200 else {}
            agent_part = next(
                (
                    p.get("name")
                    for p in (parts_data.get("participants") or [])
                    if isinstance(p, dict) and p.get("role") == "HUMAN_AGENT"
                ),
                None,
            )
            if not agent_part:
                create_res = await send(
                    "POST",
                    f"https://{_host(location)}/v2beta1/{wrapup_conv}/participants",
                    headers,
                    json.dumps({"role": "HUMAN_AGENT"}).encode(),
                )
                if create_res.status_code == 200:
                    agent_part = create_res.json().get("name")
            if isinstance(agent_part, str) and agent_part:
                wrapup_cache[conversation] = agent_part
                retry_res = await send(
                    "POST",
                    f"https://{_host(location)}/v2beta1/{agent_part}:analyzeContent",
                    headers,
                    body or None,
                )

        if retry_res is not None and retry_res.status_code == 200:
            rewritten = retry_res.text.replace(wrapup_conv, conversation)
            return Response(
                content=rewritten,
                status_code=200,
                headers={"content-type": "application/json"},
            )
    except Exception as exc:
        LOG.warning("Wrap-up analyzeContent fallback error: %s", exc)
    return None


def _is_completed_conversation_error(response: httpx.Response) -> bool:
    if response.status_code not in {400, 404, 409}:
        return False
    lowered = response.text.lower()
    return any(marker in lowered for marker in _COMPLETED_CONVERSATION_MARKERS)


async def _ensure_wrapup_participant(
    send: RequestFn,
    *,
    location: str,
    headers: dict[str, str],
    conversation: str,
    profile: str,
    wrapup_cache: dict[str, str],
    force_recreate: bool = False,
) -> tuple[str | None, str]:
    """Ensure a ``<cid>-wrapup`` helper conversation and ``HUMAN_AGENT`` participant exist."""
    if not profile or "/conversationProfiles/" not in profile:
        return None, ""
    parent = profile.rsplit("/conversationProfiles/", 1)[0]
    wrapup_cid = f"{conversation.rsplit('/', 1)[-1]}-wrapup"
    wrapup_conv = f"{parent}/conversations/{wrapup_cid}"
    if force_recreate:
        wrapup_cache.pop(conversation, None)
    cached_part = wrapup_cache.get(conversation)
    if cached_part:
        return cached_part, wrapup_conv

    req_headers = {**headers, "Content-Type": "application/json"}
    await send(
        "POST",
        f"https://{_host(location)}/v2beta1/{parent}/conversations?conversationId={wrapup_cid}",
        req_headers,
        json.dumps({"conversationProfile": profile}).encode(),
    )
    parts_res = await send(
        "GET",
        f"https://{_host(location)}/v2beta1/{wrapup_conv}/participants",
        headers,
        None,
    )
    parts_data = parts_res.json() if parts_res.status_code == 200 else {}
    agent_part = next(
        (
            p.get("name")
            for p in (parts_data.get("participants") or [])
            if isinstance(p, dict) and p.get("role") == "HUMAN_AGENT"
        ),
        None,
    )
    if not isinstance(agent_part, str) or not agent_part:
        create_res = await send(
            "POST",
            f"https://{_host(location)}/v2beta1/{wrapup_conv}/participants",
            req_headers,
            json.dumps({"role": "HUMAN_AGENT"}).encode(),
        )
        if create_res.status_code == 200:
            created_name = create_res.json().get("name")
            agent_part = created_name if isinstance(created_name, str) else None
        else:
            agent_part = None
    if isinstance(agent_part, str) and agent_part:
        wrapup_cache[conversation] = agent_part
        return agent_part, wrapup_conv
    return None, wrapup_conv


def build_uim_proxy_router(
    authority: UimSessionAuthority,
    *,
    conversation_profile: str,
    conversation_lookup: ConversationLookup,
    notifier: UimNotifier | None = None,
    token_source: UimTokenSource | None = None,
    request_fn: RequestFn | None = None,
    workflows: Any | None = None,
    publish: PublishEvent | None = None,
    bidi_suggestion_sender: BidiSuggestionSender | None = None,
    reactive_timeout_s: float | None = None,
    reactive_stream_fn: ReactiveStreamFn | None = None,
) -> APIRouter:
    del workflows, publish
    router = APIRouter(
        prefix="/api/v1/uim/df/v2beta1", tags=["uim-connector"], route_class=UimRoute
    )
    send = request_fn or _default_request
    tokens = token_source or AdcTokenSource()
    use_grpc_reactive = request_fn is None or reactive_stream_fn is not None
    default_reactive_timeout = (
        reactive_timeout_s
        if reactive_timeout_s is not None
        else (16.0 if request_fn is None else 0.0)
    )
    wrapup_cache: dict[str, str] = {}

    async def _run_grpc_reactive(
        participant_path: str,
        *,
        conversation: str,
        location: str,
        project: str,
        token: str,
        headers: dict[str, str],
        query: str,
    ) -> bytes:
        cached_wrap = wrapup_cache.get(conversation)
        target_part = cached_wrap or participant_path
        wrapup_conv = ""
        if cached_wrap and conversation_profile and "/conversationProfiles/" in conversation_profile:
            parent = conversation_profile.rsplit("/conversationProfiles/", 1)[0]
            wrapup_conv = f"{parent}/conversations/{conversation.rsplit('/', 1)[-1]}-wrapup"

        stream_timeout = reactive_timeout_s if reactive_timeout_s and reactive_timeout_s > 0 else 35.0
        try:
            env = await collect_reactive_suggestion_envelope(
                target_part,
                conversation,
                query,
                access_token=token,
                user_project=project,
                location=location,
                timeout_seconds=stream_timeout,
                stream_fn=reactive_stream_fn,
            )
        except Exception as first_exc:
            if not conversation_profile:
                raise
            LOG.info("Primary reactive gRPC query failed (%s); trying wrap-up participant", first_exc)
            wrap_part, wrapup_conv = await _ensure_wrapup_participant(
                send,
                location=location,
                headers=headers,
                conversation=conversation,
                profile=conversation_profile,
                wrapup_cache=wrapup_cache,
                force_recreate=bool(cached_wrap),
            )
            if not wrap_part:
                raise
            env = await collect_reactive_suggestion_envelope(
                wrap_part,
                conversation,
                query,
                access_token=token,
                user_project=project,
                location=location,
                timeout_seconds=stream_timeout,
                stream_fn=reactive_stream_fn,
            )

        raw = json.dumps(env)
        if wrapup_conv:
            raw = raw.replace(wrapup_conv, conversation)
        return sanitize_companion_payload(raw.encode("utf-8"))

    @router.api_route("/{path:path}", methods=["GET", "POST", "PATCH"])
    async def forward(path: str, request: Request) -> Response:
        claims = (
            notifier.decode_token(request.headers.get("authorization", ""))
            if notifier is not None
            else None
        )
        if claims is None:
            await asyncio.to_thread(authority.require_session, request)
        conversation = await asyncio.to_thread(conversation_lookup)
        try:
            raw_body = await request.body()
        except ClientDisconnect:
            return Response(status_code=204)
        if conversation_profile:
            standby = _standby_reply(
                request.method,
                path,
                standby_conversation(conversation_profile),
                conversation_profile,
                raw_body,
            )
            if standby is not None:
                return standby
        if not conversation or not _allowed(
            request.method, path, conversation, conversation_profile
        ):
            raise UimError(403, "UIM_PATH_FORBIDDEN", "The provider path is not allowed.")
        if "answerRecords/" in path and any(
            token in path for token in _LOCAL_ANSWER_RECORD_TOKENS
        ):
            return _answer_record_response(path)

        body: bytes | None = raw_body
        reactive_query = ""
        suggestion_input: dict[str, Any] | None = None
        start_mem_count = (
            len(notifier.get_reactive_pushes(conversation))
            if notifier is not None and hasattr(notifier, "get_reactive_pushes")
            else 0
        )
        if request.method == "POST" and path.endswith(":analyzeContent"):
            body, reactive_query = _normalize_reactive_analyze_request(raw_body)
            body, suggestion_input = _stamp_suggestion_input_session(body, conversation)
            if suggestion_input is not None and bidi_suggestion_sender is not None:
                dispatched = await bidi_suggestion_sender(conversation, suggestion_input)
                if dispatched:
                    return Response(
                        content=json.dumps({"humanAgentSuggestionResults": []}),
                        status_code=200,
                        headers={"content-type": "application/json"},
                    )

        location = conversation.split("/")[3]
        project = conversation.split("/")[1]
        try:
            token = await tokens.token()
        except Exception:
            raise UimError(
                503,
                "PROVIDER_AUTHENTICATION_UNAVAILABLE",
                "Provider authentication is unavailable.",
            ) from None
        headers = {
            "Authorization": f"Bearer {token}",
            "x-goog-user-project": project,
        }
        if request.headers.get("content-type"):
            headers["Content-Type"] = request.headers["content-type"]

        if (
            request.method == "POST"
            and path.endswith(":analyzeContent")
            and reactive_query
            and suggestion_input is None
            and use_grpc_reactive
        ):
            participant_path = path.removesuffix(":analyzeContent")
            try:
                grpc_bytes = await _run_grpc_reactive(
                    participant_path,
                    conversation=conversation,
                    location=location,
                    project=project,
                    token=token,
                    headers=headers,
                    query=reactive_query,
                )
            except Exception as exc:
                LOG.warning("gRPC reactive analyzeContent bridge failed: %s", exc)
                raise UimError(
                    502,
                    "PROVIDER_REACTIVE_QUERY_FAILED",
                    "The reactive assistant query failed.",
                ) from None
            return Response(
                content=grpc_bytes,
                status_code=200,
                headers={"content-type": "application/json"},
            )

        if (
            request.method == "POST"
            and path.endswith(":analyzeContent")
            and conversation in wrapup_cache
            and suggestion_input is None
        ):
            wrapup_res = await _wrapup_analyze_content(
                send,
                location=location,
                headers=headers,
                body=body,
                conversation=conversation,
                profile=conversation_profile,
                wrapup_cache=wrapup_cache,
            )
            if wrapup_res is not None:
                content_bytes = bytes(wrapup_res.body)
                if reactive_query:
                    content_bytes = await _await_real_reactive_response(
                        content_bytes,
                        reactive_query,
                        conversation=conversation,
                        notifier=notifier,
                        timeout_s=default_reactive_timeout,
                        start_mem_count=start_mem_count,
                    )
                return Response(
                    content=content_bytes,
                    status_code=200,
                    headers={"content-type": "application/json"},
                )

        target_url = f"https://{_host(location)}/v2beta1/{path}"
        if request.url.query:
            target_url = f"{target_url}?{request.url.query}"
        upstream = await send(request.method, target_url, headers, body or None)

        if "answerRecords/" in path and upstream.status_code >= 400:
            return _answer_record_response(path)

        if (
            request.method == "POST"
            and path.endswith(":analyzeContent")
            and suggestion_input is None
            and _is_completed_conversation_error(upstream)
        ):
            wrapup_res = await _wrapup_analyze_content(
                send,
                location=location,
                headers=headers,
                body=body,
                conversation=conversation,
                profile=conversation_profile,
                wrapup_cache=wrapup_cache,
            )
            if wrapup_res is not None:
                content_bytes = bytes(wrapup_res.body)
                if reactive_query:
                    content_bytes = await _await_real_reactive_response(
                        content_bytes,
                        reactive_query,
                        conversation=conversation,
                        notifier=notifier,
                        timeout_s=default_reactive_timeout,
                        start_mem_count=start_mem_count,
                    )
                return Response(
                    content=content_bytes,
                    status_code=200,
                    headers={"content-type": "application/json"},
                )

        passthrough = {
            key: value
            for key, value in upstream.headers.items()
            if key.lower() in {"content-type", "x-goog-request-id"}
        }
        content = upstream.content
        if upstream.status_code == 200:
            if request.method == "GET":
                content = _rewrite_lifecycle_state(content)
            elif request.method == "POST" and path.endswith(":analyzeContent"):
                if reactive_query:
                    content = await _await_real_reactive_response(
                        content,
                        reactive_query,
                        conversation=conversation,
                        notifier=notifier,
                        timeout_s=default_reactive_timeout,
                        retry_fn=lambda: send(request.method, target_url, headers, body or None),
                        start_mem_count=start_mem_count,
                    )
                    passthrough["content-type"] = "application/json"
                else:
                    content = sanitize_companion_payload(content)
        return Response(content=content, status_code=upstream.status_code, headers=passthrough)

    return router


__all__ = [
    "BidiSuggestionSender",
    "RequestFn",
    "UimTokenSource",
    "_await_real_reactive_response",
    "_extract_grounding_from_tool_calls",
    "_normalize_reactive_analyze_request",
    "_participant",
    "_rewrite_lifecycle_state",
    "_standby_reply",
    "_with_query_message",
    "build_uim_proxy_router",
]
