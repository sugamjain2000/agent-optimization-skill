"""E17 — does asking it to remember make it refuse to remember?

e13 opened with "Remember this: …" and the thread then insisted it retains
nothing, for nine turns. e16 stated the same fact plainly and recall was
perfect. One variable, three tries each.
"""

from probe import PROFILE_3, ask, new_conversation, new_participant

OPENERS = {
    "imperative": "Remember this: my desk code is HALIBUT-77 and I am covering the Tuesday escalation queue.",
    "statement": "My desk code is HALIBUT-77 and I am covering the Tuesday escalation queue.",
}

for label, opener in OPENERS.items():
    for attempt in (1, 2, 3):
        conversation = new_conversation(PROFILE_3)
        agent = new_participant(conversation, "HUMAN_AGENT")
        first = ask(agent, opener, timeout=90)
        second = ask(agent, "What is my desk code?", timeout=90)
        opening_answer = ((first.get("reactiveResponse") or {}).get("response") or "(nothing)").replace("\n", " ")
        recall = ((second.get("reactiveResponse") or {}).get("response") or "(nothing)").replace("\n", " ")
        verdict = "RECALLED" if "HALIBUT" in recall else "LOST    "
        print(f"{label:11s} #{attempt}  {verdict}")
        print(f"              turn 1 -> {opening_answer[:120]}")
        print(f"              turn 2 -> {recall[:120]}")
