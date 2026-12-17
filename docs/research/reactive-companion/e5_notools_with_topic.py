"""E5 — the tools-free companion, now with somewhere for the answer to go.

Profile 3 had no notification config, which is why it answered fast and empty.
Attach the same topic profile 2 uses and ask again.
"""

import json
import time

from probe import PROFILE_3, PROJECT, call, drain, new_conversation, new_participant, reactive, reactive_answer, show

status, body, _ = call(
    "PATCH",
    PROFILE_3,
    {
        "humanAgentAssistantConfig": {
            "humanAgentSuggestionConfig": {
                "companionAgent": f"projects/{PROJECT}/locations/us/companionAgents/NTgzNTY3OTk1NDY1MzY3NTUz"
            },
            "notificationConfig": {
                "topic": f"projects/{PROJECT}/topics/optum-financial-aa-pilot-suggestions-2",
                "messageFormat": "JSON",
            },
        }
    },
    params={"updateMask": "humanAgentAssistantConfig"},
)
show("profile 3 + notification topic", status, body.get("humanAgentAssistantConfig"))

QUERIES = [
    "What documentation does a member need to substantiate an HSA claim?",
    "Draft a short, friendly note telling a member their card was suspended pending documentation.",
]

for query in QUERIES:
    drain()
    conversation = new_conversation(PROFILE_3)
    agent = new_participant(conversation, "HUMAN_AGENT")
    status, inline, elapsed = reactive(agent, query)
    print(f"\n##### {query}\ninline HTTP {status} in {elapsed:.2f}s, answerRecord="
          f"{reactive_answer(inline)['answers'][0]['answerRecord'].rsplit('/', 1)[-1]}")
    started = time.time()
    got = False
    while time.time() - started < 60 and not got:
        for payload in drain():
            elapsed_push = time.time() - started
            for entry in payload.get("suggestionResults", []):
                response = entry.get("generateCompanionSuggestionsResponse")
                if not response:
                    continue
                reactive_response = (response.get("companionSuggestion") or {}).get("reactiveResponse")
                got = True
                print(f"  push at +{elapsed_push:.1f}s  answerRecord={response.get('answerRecord', '').rsplit('/', 1)[-1]}")
                print("  " + json.dumps(reactive_response, indent=2)[:2500].replace("\n", "\n  "))
        time.sleep(2)
    if not got:
        print("  no companion answer on the feed within 60s")
