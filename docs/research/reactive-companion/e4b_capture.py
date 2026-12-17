"""E4b — full capture of everything one reactive query produces, both channels."""

import json
import sys
import time

from probe import PROFILE_2, drain, new_conversation, new_participant, reactive, reactive_answer

QUERY = sys.argv[1] if len(sys.argv) > 1 else "What documentation does a member need to substantiate an HSA claim?"
OUT = sys.argv[2] if len(sys.argv) > 2 else "capture.json"

drain()
conversation = new_conversation(PROFILE_2)
agent = new_participant(conversation, "HUMAN_AGENT")
status, inline, elapsed = reactive(agent, QUERY)
print(f"query: {QUERY}\nconversation: {conversation}\ninline HTTP {status} in {elapsed:.2f}s")
print("inline answer:", json.dumps(reactive_answer(inline))[:400])

pushes = []
started = time.time()
while time.time() - started < 60:
    for payload in drain():
        pushes.append({"at": round(time.time() - started, 1), "payload": payload})
        print(f"  push at +{pushes[-1]['at']}s: {sorted(payload.keys())}")
    time.sleep(2)

with open(OUT, "w") as handle:
    json.dump({"query": QUERY, "conversation": conversation, "inline": inline, "pushes": pushes}, handle, indent=2)
print(f"\nwrote {OUT} ({len(pushes)} push messages)")
