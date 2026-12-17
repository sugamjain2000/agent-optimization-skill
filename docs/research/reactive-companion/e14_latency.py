"""E14 — where do the ~25 seconds actually go?

Splits submit time, Pub/Sub publish time (the server's own timestamp) and the
time our puller sees the message, for three queries.
"""

import base64
import json
import time
from datetime import UTC, datetime

from probe import PROFILE_3, PROJECT, drain, new_conversation, new_participant, pubsub, reactive, reactive_answer

SUBSCRIPTION = f"projects/{PROJECT}/subscriptions/suggestions-2-probe"
QUERIES = [
    "In one sentence, what is a health savings account?",
    "Give me three reasons a card transaction is declined.",
    "Write one friendly sentence telling a member their documentation was received.",
]

conversation = new_conversation(PROFILE_3)
agent = new_participant(conversation, "HUMAN_AGENT")
print("conversation:", conversation)

for query in QUERIES:
    drain(SUBSCRIPTION)
    submitted_at = datetime.now(UTC)
    monotonic = time.perf_counter()
    status, inline, submit_seconds = reactive(agent, query)
    wanted = reactive_answer(inline)["answers"][0]["answerRecord"]

    found = None
    while time.perf_counter() - monotonic < 120 and not found:
        code, body = pubsub("POST", f"{SUBSCRIPTION}:pull", {"maxMessages": 50})
        for entry in body.get("receivedMessages") or []:
            message = entry.get("message", {})
            payload = json.loads(base64.b64decode(message.get("data", "")))
            pubsub("POST", f"{SUBSCRIPTION}:acknowledge", {"ackIds": [entry["ackId"]]})
            for result in payload.get("suggestionResults", []):
                response = result.get("generateCompanionSuggestionsResponse")
                if response and response.get("answerRecord") == wanted:
                    found = {
                        "publishTime": message.get("publishTime"),
                        "seen_at_seconds": round(time.perf_counter() - monotonic, 2),
                        "text": (response.get("companionSuggestion") or {}).get("reactiveResponse", {}).get("response"),
                    }
    published = datetime.fromisoformat(found["publishTime"].replace("Z", "+00:00"))
    print(
        f"\nQ: {query}\n"
        f"   analyzeContent returned in   {submit_seconds:.2f}s\n"
        f"   answer published at          +{(published - submitted_at).total_seconds():.2f}s  (Pub/Sub publishTime)\n"
        f"   our puller saw it at         +{found['seen_at_seconds']:.2f}s\n"
        f"   A: {(found['text'] or '')[:160]}"
    )
