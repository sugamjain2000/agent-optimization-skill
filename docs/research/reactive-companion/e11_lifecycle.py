"""E11 — what is a conversation, for a copilot?

1  Is the reactive thread isolated per conversation?
2  Does a COMPLETED conversation still take reactive queries?
3  One more attempt at a confirmation-required action reactively.
"""

import json

from probe import PROFILE_2, PROFILE_3, ask, call, new_conversation, new_participant, show

print("### 1 · isolation — a fresh conversation should remember nothing")
conversation = new_conversation(PROFILE_3)
agent = new_participant(conversation, "HUMAN_AGENT")
result = ask(agent, "What kind of case did I say I was working?")
print("A:", (result.get("reactiveResponse") or {}).get("response"))

print("\n### 2 · a completed conversation")
status, body, _ = call("POST", f"{conversation}:complete", {})
print("complete ->", status, body.get("lifecycleState"))
result = ask(agent, "Are you still there? What is 2 + 2?", timeout=60)
if result.get("status"):
    print("reactive after complete -> HTTP", result["status"], json.dumps(result.get("error"))[:400])
else:
    print("reactive after complete:", (result.get("reactiveResponse") or {}).get("response"),
          f"({result.get('answer_seconds', result.get('timed_out_after'))}s)")

print("\n### 3 · confirmation-required action, reactively")
conversation2 = new_conversation(PROFILE_2)
agent2 = new_participant(conversation2, "HUMAN_AGENT")
for query in (
    "Order a replacement card for member AB-12345.",
    "The member wants a replacement card sent to their address on file. Please order it.",
):
    result = ask(agent2, query, timeout=120)
    reactive_response = result.get("reactiveResponse") or {}
    print(f"\nQ: {query}\nA: {reactive_response.get('response')}")
    for wrapper in reactive_response.get("toolCalls") or []:
        info = (wrapper.get("toolCallInfo") or {}).get("toolCall") or {}
        print(f"  TOOL {info.get('toolDisplayName')} state={info.get('state', '(unset)')} "
              f"params={json.dumps(info.get('inputParameters'))[:140]}")
