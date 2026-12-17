"""E12 — propose, confirm, execute: does suggestionInput close the loop?"""

import json
import time
import uuid
from datetime import UTC, datetime

from probe import PROFILE_2, ask, call, drain, new_conversation, new_participant

conversation = new_conversation(PROFILE_2)
agent = new_participant(conversation, "HUMAN_AGENT")
print("conversation:", conversation)

result = ask(agent, "Order a replacement card for member AB-12345.", timeout=120)
reactive_response = result.get("reactiveResponse") or {}
print("A:", reactive_response.get("response"))

pending = None
for wrapper in reactive_response.get("toolCalls") or []:
    info = (wrapper.get("toolCallInfo") or {}).get("toolCall") or {}
    print(f"  TOOL {info.get('toolDisplayName')} state={info.get('state')} answerRecord={info.get('answerRecord')}")
    if info.get("state") == "NEEDS_CONFIRMATION":
        pending = info

if not pending:
    raise SystemExit("no NEEDS_CONFIRMATION tool call to confirm")

drain()
body = {
    "suggestionInput": {
        "action": "CONFIRM",
        "answerRecord": pending["answerRecord"],
        "parameters": pending.get("inputParameters") or {},
        "sendTime": datetime.now(UTC).isoformat(),
    },
    "requestId": uuid.uuid4().hex,
    "messageSendTime": datetime.now(UTC).isoformat(),
}
status, response, elapsed = call("POST", f"{agent}:analyzeContent", body)
print(f"\nCONFIRM -> HTTP {status} in {elapsed:.2f}s")
print(json.dumps(response, indent=2)[:2000])

print("\nwatching the feed for what the confirmation did (60s)...")
started = time.time()
while time.time() - started < 60:
    for payload in drain():
        print(f"\n--- push at +{time.time() - started:.1f}s ---")
        print(json.dumps(payload, indent=2)[:3000])
    time.sleep(2)
