"""E8 — two ways to give an embedded copilot the host's data.

A  conversations:ingestContextReferences — a named JSON/text blob on the conversation
B  a seeded END_USER transcript turn carrying the same facts

The question in both cases: does a reactive answer use it? The fact under test
is invented, so it cannot come from anywhere else.
"""

import json

from probe import PROFILE_3, ask, call, new_conversation, new_participant, plain, show

RECORD = {
    "case_id": "CASE-90210",
    "member_id": "M-8830012",
    "member_name": "Rowan Vega",
    "card_status": "SUSPENDED_PENDING_DOCUMENTATION",
    "available_balance_usd": 412.55,
    "pending_deposit_usd": 75.00,
    "rejected_document_reason": "receipt was missing the provider's tax id",
    "assigned_analyst": "Devin Okafor",
}
QUESTION = "Why was the document on this case rejected, and who is the assigned analyst?"

print("### A · ingestContextReferences")
conversation = new_conversation(PROFILE_3)
agent = new_participant(conversation, "HUMAN_AGENT")
status, body, _ = call(
    "POST",
    f"{conversation}:ingestContextReferences",
    {
        "contextReferences": {
            "open_case_record": {
                "updateMode": "OVERWRITE",
                "languageCode": "en-US",
                "contextContents": [{"content": json.dumps(RECORD), "contentFormat": "JSON"}],
            }
        }
    },
)
show("ingest", status, body)
result = ask(agent, QUESTION)
print(f"A answer ({result.get('answer_seconds')}s): {(result.get('reactiveResponse') or {}).get('response')}\n")

print("### B · seeded END_USER transcript turn")
conversation_b = new_conversation(PROFILE_3)
agent_b = new_participant(conversation_b, "HUMAN_AGENT")
caller_b = new_participant(conversation_b, "END_USER")
status, _, _ = plain(
    caller_b,
    "Hi, this is Rowan Vega, member M-8830012, case CASE-90210. My receipt was rejected because it "
    "was missing the provider's tax id, and Devin Okafor is the analyst reviewing it.",
)
print("seeded END_USER turn ->", status)
result_b = ask(agent_b, QUESTION)
print(f"B answer ({result_b.get('answer_seconds')}s): {(result_b.get('reactiveResponse') or {}).get('response')}")

with open("context-injection.json", "w") as handle:
    json.dump({"ingest": result, "transcript": result_b}, handle, indent=2)
