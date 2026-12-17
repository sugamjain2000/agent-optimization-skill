"""E1 — does a HUMAN_AGENT-only conversation accept a reactive query?

Three shapes, same companion (tools ON, the known blocker in place):
  A  HUMAN_AGENT participant only, no END_USER participant at all
  B  both participants created, no END_USER turn ever sent
  C  both participants, one END_USER turn seeded first  (the known baseline)
"""

import json

from probe import PROFILE_2, new_conversation, new_participant, plain, reactive, reactive_answer, show

QUERY = "What documentation does a member need to substantiate an HSA claim?"


def run(label: str, *, end_user: bool, seed: bool) -> None:
    conversation = new_conversation(PROFILE_2)
    agent = new_participant(conversation, "HUMAN_AGENT")
    if end_user:
        caller = new_participant(conversation, "END_USER")
        if seed:
            status, body, elapsed = plain(caller, "Hi, this is member M-4471982 calling about my HSA card.")
            print(f"[{label}] seed END_USER turn -> {status} in {elapsed:.2f}s")

    status, body, elapsed = reactive(agent, QUERY)
    print(f"\n##### {label}  conversation={conversation.rsplit('/', 1)[-1]}")
    print(f"reactive -> HTTP {status} in {elapsed:.2f}s")
    if status != 200:
        print(json.dumps(body, indent=2)[:3000])
        return
    print(json.dumps(reactive_answer(body), indent=2)[:6000])
    print("top-level keys:", sorted(body.keys()))


run("A · HUMAN_AGENT only", end_user=False, seed=False)
run("B · both participants, no caller turn", end_user=True, seed=False)
run("C · both participants, caller turn seeded", end_user=True, seed=True)
