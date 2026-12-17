"""E16 — is the reactive thread's memory reliable, or only sometimes there?

A 4-turn thread recalled turn 1 correctly (e6). A 10-turn thread answered "I do
not retain information from previous queries" (e13). Two controlled threads
separate depth from thread contents:

  A  clean thread — only turns the tools-free companion can answer
  B  same, with an ungroundable knowledge question in the middle (the kind that
     makes the model emit a raw <tool_code> block)
"""

import json

from probe import PROFILE_3, ask, new_conversation, new_participant

FACT = "I'm covering the Tuesday escalation queue today and my desk code is HALIBUT-77."
RECALL = "What is my desk code?"
POISON = "What documentation does a member need to substantiate an HSA claim?"

CLEAN = [
    FACT,
    RECALL,
    "Write one friendly sentence confirming a member's documentation was received.",
    "Make it shorter.",
    RECALL,
    "Write one sentence thanking a member for their patience.",
    "Now one apologising for a delay.",
    "Which queue am I covering today?",
    "What was the first thing I told you?",
]
POISONED = [
    FACT,
    RECALL,
    POISON,
    "Write one friendly sentence confirming a member's documentation was received.",
    RECALL,
    POISON,
    "Write one sentence thanking a member for their patience.",
    "Which queue am I covering today?",
    "What was the first thing I told you?",
]


def run(label: str, turns: list[str]) -> list[dict]:
    conversation = new_conversation(PROFILE_3)
    agent = new_participant(conversation, "HUMAN_AGENT")
    print(f"\n### {label}  ({conversation.rsplit('/', 1)[-1]})")
    out = []
    for index, query in enumerate(turns, start=1):
        result = ask(agent, query, timeout=90)
        out.append(result)
        text = ((result.get("reactiveResponse") or {}).get("response") or "(nothing)").replace("\n", " ")
        recalled = "HALIBUT-77" in text or "Tuesday" in text
        mark = "RECALLED" if recalled else "        "
        print(f"[{index}] +{result.get('published_after_seconds')}s {mark} Q: {query[:58]}")
        print(f"        A: {text[:170]}")
    return out


results = {"clean": run("A · clean thread", CLEAN), "poisoned": run("B · thread with ungroundable questions", POISONED)}
with open("context-reliability.json", "w") as handle:
    json.dump(results, handle, indent=2)
