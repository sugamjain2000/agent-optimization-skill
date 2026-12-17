"""Live probe for the reactive-only copilot spike.

Talks straight to Dialogflow v2beta1 with ADC. Every subcommand prints the raw
response so a finding can be checked against the wire, not against a summary.

    ./spikes/reactive-copilot/probe.py <command> [args]
"""

from __future__ import annotations

import json
import sys
import time
import uuid
from datetime import UTC, datetime
from typing import Any

import google.auth
import google.auth.transport.requests
import httpx

PROJECT = "losoya-demo-1"
LOCATION = "us"
BASE = f"https://{LOCATION}-dialogflow.googleapis.com/v2beta1/"
PARENT = f"projects/{PROJECT}/locations/{LOCATION}"
PROFILE_2 = f"{PARENT}/conversationProfiles/k5PqJ3dURS2Ri405IzAUxw"
COMPANION_2 = f"{PARENT}/companionAgents/MTQ1Mjc2MjcyMzU0Nzg3MzI4MQ"

_credentials: Any = None


def token() -> str:
    global _credentials
    if _credentials is None:
        _credentials, _ = google.auth.default(
            scopes=["https://www.googleapis.com/auth/cloud-platform"]
        )
    if not _credentials.valid:
        _credentials.refresh(google.auth.transport.requests.Request())
    return str(_credentials.token)


def call(
    method: str,
    path: str,
    body: Any = None,
    params: dict[str, str] | None = None,
) -> tuple[int, Any, float]:
    """One REST call. Returns (status, decoded body, elapsed seconds)."""

    started = time.perf_counter()
    response = httpx.request(
        method,
        f"{BASE}{path}",
        json=body,
        params=params,
        headers={
            "Authorization": f"Bearer {token()}",
            "Content-Type": "application/json",
            "x-goog-user-project": PROJECT,
        },
        timeout=120.0,
    )
    elapsed = time.perf_counter() - started
    try:
        decoded = response.json()
    except ValueError:
        decoded = {"_raw": response.text}
    return response.status_code, decoded, elapsed


def show(label: str, status: int, body: Any, elapsed: float | None = None) -> None:
    timing = f"  {elapsed:.2f}s" if elapsed is not None else ""
    print(f"\n=== {label}  [{status}]{timing} ===")
    print(json.dumps(body, indent=2)[:20000])


# --- conversation helpers -------------------------------------------------


def new_conversation(profile: str = PROFILE_2) -> str:
    status, body, _ = call(
        "POST", f"{PARENT}/conversations", {"conversationProfile": profile}
    )
    if status != 200:
        show("create conversation FAILED", status, body)
        sys.exit(1)
    return str(body["name"])


def new_participant(conversation: str, role: str) -> str:
    status, body, _ = call("POST", f"{conversation}/participants", {"role": role})
    if status != 200:
        show(f"create {role} participant FAILED", status, body)
        sys.exit(1)
    return str(body["name"])


def reactive(participant: str, query: str) -> tuple[int, Any, float]:
    return call(
        "POST",
        f"{participant}:analyzeContent",
        {
            "assistQueryParams": {"isReactiveQuery": True},
            "textInput": {"text": query, "languageCode": "en-US"},
            "requestId": uuid.uuid4().hex,
            "messageSendTime": datetime.now(UTC).isoformat(),
        },
    )


def plain(participant: str, text: str) -> tuple[int, Any, float]:
    return call(
        "POST",
        f"{participant}:analyzeContent",
        {
            "textInput": {"text": text, "languageCode": "en-US"},
            "requestId": uuid.uuid4().hex,
            "messageSendTime": datetime.now(UTC).isoformat(),
        },
    )


def reactive_answer(body: Any) -> dict[str, Any]:
    """Pull the reactive answer out of an analyzeContent response."""

    results = body.get("humanAgentSuggestionResults") or []
    out: dict[str, Any] = {"count": len(results), "answers": []}
    for entry in results:
        response = entry.get("generateCompanionSuggestionsResponse") or {}
        suggestion = response.get("companionSuggestion") or {}
        reactive_response = suggestion.get("reactiveResponse") or {}
        out["answers"].append(
            {
                "answerRecord": response.get("answerRecord"),
                "suggestionKeys": sorted(suggestion.keys()),
                "text": reactive_response.get("response"),
                "toolCalls": reactive_response.get("toolCalls"),
                "grounding": reactive_response.get("groundingMetadata"),
                "error": entry.get("error"),
            }
        )
    return out


PROFILE_3 = f"{PARENT}/conversationProfiles/lIokoUNETk-qn2ZDHjQasg"
COMPANION_3 = f"{PARENT}/companionAgents/NTgzNTY3OTk1NDY1MzY3NTUz"


PUBSUB = "https://pubsub.googleapis.com/v1/"
SUBSCRIPTION_2 = f"projects/{PROJECT}/subscriptions/suggestions-2-probe"


def pubsub(method: str, path: str, body: Any = None) -> tuple[int, Any]:
    response = httpx.request(
        method,
        f"{PUBSUB}{path}",
        json=body,
        headers={
            "Authorization": f"Bearer {token()}",
            "Content-Type": "application/json",
            "x-goog-user-project": PROJECT,
        },
        timeout=60.0,
    )
    try:
        return response.status_code, response.json()
    except ValueError:
        return response.status_code, {"_raw": response.text}


def pull_once(subscription: str = SUBSCRIPTION_2) -> list[tuple[Any, str]]:
    """One non-blocking pull, acked. Returns [(payload, publishTime)].

    A plain pull long-polls, so a loop that keeps pulling until empty pays a
    ~20s stall on the final call — which is exactly how this harness first
    mis-measured reactive latency as ~25s when the answer had been published
    in under two seconds.
    """

    import base64

    status, body = pubsub(
        "POST", f"{subscription}:pull", {"maxMessages": 100, "returnImmediately": True}
    )
    received = body.get("receivedMessages") or [] if status == 200 else []
    if not received:
        return []
    pubsub("POST", f"{subscription}:acknowledge", {"ackIds": [e["ackId"] for e in received]})
    out: list[tuple[Any, str]] = []
    for entry in received:
        message = entry.get("message", {})
        try:
            out.append((json.loads(base64.b64decode(message.get("data", ""))), message.get("publishTime", "")))
        except Exception:
            out.append(({"_undecodable": True}, message.get("publishTime", "")))
    return out


def drain(subscription: str = SUBSCRIPTION_2, *, quiet: bool = True) -> list[Any]:
    """Pull and ack everything waiting. Returns the decoded payloads."""

    import base64

    out: list[Any] = []
    for _ in range(10):
        status, body = pubsub(
            "POST", f"{subscription}:pull", {"maxMessages": 100, "returnImmediately": True}
        )
        received = body.get("receivedMessages") or [] if status == 200 else []
        if not received:
            break
        ack_ids = [entry["ackId"] for entry in received]
        pubsub("POST", f"{subscription}:acknowledge", {"ackIds": ack_ids})
        for entry in received:
            raw = entry.get("message", {}).get("data", "")
            try:
                out.append(json.loads(base64.b64decode(raw)))
            except Exception:
                out.append({"_undecodable": raw[:200]})
    if not quiet:
        print(f"drained {len(out)} message(s)")
    return out


def ask(agent: str, query: str, *, timeout: float = 90.0, subscription: str | None = None) -> dict[str, Any]:
    """One reactive turn, end to end: submit, then wait for the answer on the feed.

    The inline response is only a receipt carrying the answerRecord; the answer
    itself arrives asynchronously and is correlated by that same record.
    """

    feed = subscription or SUBSCRIPTION_2
    drain(feed)
    submitted = datetime.now(UTC)
    started = time.perf_counter()
    status, inline, submit_seconds = reactive(agent, query)
    if status != 200:
        return {"query": query, "error": inline, "status": status}
    records = reactive_answer(inline)["answers"]
    wanted = records[0]["answerRecord"] if records else None
    other: list[Any] = []
    while time.perf_counter() - started < timeout:
        for payload, publish_time in pull_once(feed):
            for entry in payload.get("suggestionResults", []):
                response = entry.get("generateCompanionSuggestionsResponse")
                if response and response.get("answerRecord") == wanted:
                    suggestion = response.get("companionSuggestion") or {}
                    published = None
                    if publish_time:
                        published = round(
                            (
                                datetime.fromisoformat(publish_time.replace("Z", "+00:00")) - submitted
                            ).total_seconds(),
                            2,
                        )
                    return {
                        "query": query,
                        "answerRecord": wanted,
                        "submit_seconds": round(submit_seconds, 2),
                        "published_after_seconds": published,
                        "observed_after_seconds": round(time.perf_counter() - started, 2),
                        "reactiveResponse": suggestion.get("reactiveResponse"),
                        "guidances": suggestion.get("guidances"),
                        "other_traffic": other,
                    }
                other.append(entry)
        time.sleep(0.5)
    return {
        "query": query,
        "answerRecord": wanted,
        "submit_seconds": round(submit_seconds, 2),
        "timed_out_after": timeout,
        "other_traffic": other,
    }
