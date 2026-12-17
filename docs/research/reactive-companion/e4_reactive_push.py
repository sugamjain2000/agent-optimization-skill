"""E4 — does the reactive answer arrive on the Pub/Sub suggestions feed?

Profile 2 has a notification topic and a pull subscription. Fire one reactive
query into a HUMAN_AGENT-only conversation, then watch the feed.
"""

import json
import time

from probe import PROFILE_2, SUBSCRIPTION_2, drain, new_conversation, new_participant, reactive, reactive_answer

QUERY = "What documentation does a member need to substantiate an HSA claim?"

print("draining the subscription first...")
drain(quiet=False)

conversation = new_conversation(PROFILE_2)
agent = new_participant(conversation, "HUMAN_AGENT")
print("conversation:", conversation)

status, body, elapsed = reactive(agent, QUERY)
print(f"\nreactive HTTP {status} in {elapsed:.2f}s")
print("inline:", json.dumps(reactive_answer(body))[:600])

print("\nwatching the push feed for 45s...")
started = time.time()
found = 0
while time.time() - started < 45:
    for payload in drain():
        found += 1
        print(f"\n--- push message at +{time.time() - started:.1f}s ---")
        print(json.dumps(payload, indent=2)[:6000])
    time.sleep(2)
print(f"\ntotal push messages: {found}")
