"""E2b — reactive query against the tools-free companion, HUMAN_AGENT only."""

import json

from probe import PROFILE_3, new_conversation, new_participant, reactive, reactive_answer

QUERIES = [
    "What documentation does a member need to substantiate an HSA claim?",
    "Draft a short, friendly note telling a member their card was suspended pending documentation.",
    "What is member M-4471982's available balance?",
]

conversation = new_conversation(PROFILE_3)
agent = new_participant(conversation, "HUMAN_AGENT")
print("conversation:", conversation)

for query in QUERIES:
    status, body, elapsed = reactive(agent, query)
    print(f"\n##### {query}\nHTTP {status} in {elapsed:.2f}s")
    if status != 200:
        print(json.dumps(body, indent=2)[:2000])
        continue
    print(json.dumps(reactive_answer(body), indent=2)[:8000])
