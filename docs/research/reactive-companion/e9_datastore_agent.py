"""E9 — does guidanceSkillConfig.dataStoreAgent feed reactive answers?

Companion 3 has no tools, so anything grounded can only have come from the
data-store agent.
"""

import json

from probe import COMPANION_2, COMPANION_3, PROFILE_3, PROJECT, ask, call, new_conversation, new_participant, show

KB_AGENT = f"projects/{PROJECT}/locations/us/agents/12d16f39-92c1-4fa7-92b9-c1cef9227769"

status, source, _ = call("GET", COMPANION_2)
guidance = dict(source["skillConfigs"][0]["guidanceSkillConfig"])
guidance["dataStoreAgent"] = KB_AGENT

status, body, _ = call(
    "PATCH",
    COMPANION_3,
    {"skillConfigs": [{"skillTriggeringEvent": "CUSTOMER_MESSAGE", "guidanceSkillConfig": guidance}]},
    params={"updateMask": "skill_configs"},
)
show(
    "companion 3 + dataStoreAgent",
    status,
    {"dataStoreAgent": (body.get("skillConfigs") or [{}])[0].get("guidanceSkillConfig", {}).get("dataStoreAgent")},
)

QUERIES = [
    "What documentation does a member need to substantiate an HSA claim?",
    "What is the policy on a card suspended for missing documentation?",
]

conversation = new_conversation(PROFILE_3)
agent = new_participant(conversation, "HUMAN_AGENT")
print("conversation:", conversation)

results = []
for query in QUERIES:
    result = ask(agent, query)
    results.append(result)
    reactive_response = result.get("reactiveResponse") or {}
    print(f"\n--- {query}  ({result.get('answer_seconds', result.get('timed_out_after'))}s)")
    print("A:", reactive_response.get("response"))
    grounding = reactive_response.get("groundingMetadata")
    print("grounding:", json.dumps(grounding)[:1200] if grounding else "NONE")
    print("toolCalls:", "present" if reactive_response.get("toolCalls") else "none")

with open("datastore-agent.json", "w") as handle:
    json.dump(results, handle, indent=2)
