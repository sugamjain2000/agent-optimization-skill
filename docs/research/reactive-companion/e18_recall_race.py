"""E18 — why recall sometimes fails: a commit race, or the copilot's own refusal?

Same opener every time. Two variables:
  delay   0s or 5s between stating the fact and asking for it back
  retry   ask a second time when the first recall misses
"""

import json
import time

from probe import PROFILE_3, ask, new_conversation, new_participant

FACT = "My desk code is HALIBUT-77 and I am covering the Tuesday escalation queue."
RECALL = "What is my desk code?"

rows = []
for delay in (0, 5):
    for attempt in range(1, 5):
        conversation = new_conversation(PROFILE_3)
        agent = new_participant(conversation, "HUMAN_AGENT")
        first = ask(agent, FACT, timeout=90)
        if delay:
            time.sleep(delay)
        second = ask(agent, RECALL, timeout=90)
        first_text = ((first.get("reactiveResponse") or {}).get("response") or "(nothing)").replace("\n", " ")
        recall_1 = ((second.get("reactiveResponse") or {}).get("response") or "(nothing)").replace("\n", " ")
        recall_2 = ""
        if "HALIBUT" not in recall_1:
            third = ask(agent, RECALL, timeout=90)
            recall_2 = ((third.get("reactiveResponse") or {}).get("response") or "(nothing)").replace("\n", " ")
        rows.append(
            {
                "delay": delay,
                "attempt": attempt,
                "turn1": first_text,
                "recall_1": recall_1,
                "recall_2": recall_2,
                "hit_1": "HALIBUT" in recall_1,
                "hit_2": "HALIBUT" in recall_2,
            }
        )
        print(
            f"delay={delay}s #{attempt}  first={'HIT ' if rows[-1]['hit_1'] else 'miss'}"
            f"  retry={'HIT ' if rows[-1]['hit_2'] else ('miss' if recall_2 else '-')}"
            f"\n   turn1: {first_text[:110]}"
            f"\n   recall: {recall_1[:110]}"
            + (f"\n   retry:  {recall_2[:110]}" if recall_2 else "")
        )

hits = sum(row["hit_1"] for row in rows)
retry_hits = sum(row["hit_2"] for row in rows)
print(f"\nfirst-ask recall: {hits}/{len(rows)}   recovered on retry: {retry_hits}/{len(rows) - hits}")
with open("recall-race.json", "w") as handle:
    json.dump(rows, handle, indent=2)
