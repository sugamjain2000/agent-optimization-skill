"""E10 — can a reactive turn get things done?

Companion 2 has three CES tools and four workflow operations. Ask reactively
for each kind and read what the tool calls actually did:
  1  a data fetch      get_member_context      (NOT_REQUIRED confirmation)
  2  knowledge         optum_financial_policy_search
  3  an action         order_new_card          (REQUIRED confirmation)
Then try to confirm the pending action through suggestionInput.
"""

import json
import uuid
from datetime import UTC, datetime

from probe import PROFILE_2, ask, call, new_conversation, new_participant

TURNS = [
    "Pull up member M-4471982 and tell me their card status and available balance.",
    "What is the policy on documentation for a suspended card?",
    "Order a replacement card for member M-4471982.",
]

conversation = new_conversation(PROFILE_2)
agent = new_participant(conversation, "HUMAN_AGENT")
print("conversation:", conversation)

results = []
for query in TURNS:
    result = ask(agent, query, timeout=120)
    results.append(result)
    reactive_response = result.get("reactiveResponse") or {}
    print(f"\n--- {query}  ({result.get('answer_seconds', result.get('timed_out_after'))}s)")
    print("A:", reactive_response.get("response"))
    for wrapper in reactive_response.get("toolCalls") or []:
        info = wrapper.get("toolCallInfo") or {}
        tool_call = info.get("toolCall") or {}
        tool_result = info.get("toolCallResult") or {}
        print(
            f"  TOOL {tool_call.get('toolDisplayName') or tool_call.get('action')}"
            f"  state={tool_call.get('state', '(unset)')}"
            f"  params={json.dumps(tool_call.get('inputParameters'))[:160]}"
        )
        print(
            f"       result content={json.dumps(tool_result.get('content'))[:220]} "
            f"error={json.dumps(tool_result.get('error'))[:200]}"
        )

# Try to confirm whatever came back needing confirmation.
pending = None
for result in results:
    for wrapper in (result.get("reactiveResponse") or {}).get("toolCalls") or []:
        tool_call = (wrapper.get("toolCallInfo") or {}).get("toolCall") or {}
        if tool_call.get("state") == "NEEDS_CONFIRMATION":
            pending = tool_call

print("\n### confirmation gate")
if not pending:
    print("nothing came back NEEDS_CONFIRMATION")
else:
    print("confirming:", pending.get("toolDisplayName"), pending.get("answerRecord"))
    status, body, elapsed = call(
        "POST",
        f"{agent}:analyzeContent",
        {
            "suggestionInput": {
                "action": "CONFIRM",
                "answerRecord": pending.get("answerRecord"),
                "parameters": pending.get("inputParameters") or {},
                "sendTime": datetime.now(UTC).isoformat(),
            },
            "requestId": uuid.uuid4().hex,
            "messageSendTime": datetime.now(UTC).isoformat(),
        },
    )
    print(f"suggestionInput CONFIRM -> HTTP {status} in {elapsed:.2f}s")
    print(json.dumps(body, indent=2)[:2500])

with open("reactive-tools.json", "w") as handle:
    json.dump(results, handle, indent=2)
