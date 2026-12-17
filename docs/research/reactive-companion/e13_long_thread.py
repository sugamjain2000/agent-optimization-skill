"""E13 — how far does one conversation carry as a copilot thread?

Ten turns in one conversation, with a fact planted on turn 1 and recalled on
turn 10, and latency measured on every turn.
"""

import json

from probe import PROFILE_3, PROJECT, ask, new_conversation, new_participant

SUBSCRIPTION = f"projects/{PROJECT}/subscriptions/suggestions-2-probe-b"

TURNS = [
    "Remember this: my desk code is HALIBUT-77 and I am covering the Tuesday escalation queue.",
    "What is a health savings account, in one sentence?",
    "What is a flexible spending account, in one sentence?",
    "Which of those two lets funds roll over year to year?",
    "Summarize the difference in one line I could read to a member.",
    "Now write it more warmly.",
    "What are three reasons a card transaction might be declined?",
    "Rank those three by how often you would expect them.",
    "Which queue did I say I was covering?",
    "What is my desk code?",
]

conversation = new_conversation(PROFILE_3)
agent = new_participant(conversation, "HUMAN_AGENT")
print("conversation:", conversation)

results = []
for index, query in enumerate(TURNS, start=1):
    result = ask(agent, query, timeout=120, subscription=SUBSCRIPTION)
    results.append(result)
    text = (result.get("reactiveResponse") or {}).get("response")
    seconds = result.get("answer_seconds", result.get("timed_out_after"))
    print(f"\n[{index:2d}] {seconds}s  Q: {query}\n     A: {(text or '(nothing)')[:400]}")

with open("long-thread.json", "w") as handle:
    json.dump({"conversation": conversation, "turns": results}, handle, indent=2)
