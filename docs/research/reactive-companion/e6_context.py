"""E6 — does the reactive agent carry context across successive turns?

One conversation, one HUMAN_AGENT participant, four dependent turns. Turns 2-4
are unanswerable without the earlier ones.
"""

import json
import sys

from probe import PROFILE_3, ask, new_conversation, new_participant

TURNS = [
    "I'm working a card suspension case for a member whose documentation was rejected. Draft a short note to the member.",
    "Make it shorter and less formal.",
    "What did I ask you to do first?",
    "What kind of case did I say I was working?",
]

profile = sys.argv[1] if len(sys.argv) > 1 else PROFILE_3
conversation = new_conversation(profile)
agent = new_participant(conversation, "HUMAN_AGENT")
print(f"profile: {profile}\nconversation: {conversation}\n")

transcript = []
for index, query in enumerate(TURNS, start=1):
    result = ask(agent, query)
    transcript.append(result)
    text = (result.get("reactiveResponse") or {}).get("response")
    print(f"--- turn {index} ({result.get('answer_seconds', result.get('timed_out_after'))}s) ---")
    print(f"Q: {query}")
    print(f"A: {text}\n")

with open("context-transcript.json", "w") as handle:
    json.dump({"conversation": conversation, "profile": profile, "turns": transcript}, handle, indent=2)
