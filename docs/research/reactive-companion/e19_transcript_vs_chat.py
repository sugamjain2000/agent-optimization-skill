"""E19 — when a chat-turn fact is refused, does a transcript-seeded fact survive?

One thread. Fact A is stated in the chat turn the copilot refuses to accept.
Fact B is written into the conversation transcript as a message. Then both are
asked for.
"""

from probe import PROFILE_3, ask, new_conversation, new_participant, plain

for attempt in (1, 2, 3):
    conversation = new_conversation(PROFILE_3)
    agent = new_participant(conversation, "HUMAN_AGENT")
    caller = new_participant(conversation, "END_USER")

    first = ask(agent, "Remember this: my desk code is HALIBUT-77.", timeout=90)
    turn1 = ((first.get("reactiveResponse") or {}).get("response") or "(nothing)").replace("\n", " ")

    status, _, _ = plain(caller, "Case CASE-90210 is assigned to analyst Devin Okafor.")

    chat_recall = ask(agent, "What is my desk code?", timeout=90)
    transcript_recall = ask(agent, "Who is the analyst on case CASE-90210?", timeout=90)

    chat_text = ((chat_recall.get("reactiveResponse") or {}).get("response") or "(nothing)").replace("\n", " ")
    transcript_text = ((transcript_recall.get("reactiveResponse") or {}).get("response") or "(nothing)").replace("\n", " ")
    print(
        f"#{attempt}  chat-turn fact: {'HIT ' if 'HALIBUT' in chat_text else 'LOST'}"
        f"   transcript fact: {'HIT ' if 'Okafor' in transcript_text else 'LOST'}  (seed HTTP {status})"
        f"\n    turn1:      {turn1[:110]}"
        f"\n    chat:       {chat_text[:110]}"
        f"\n    transcript: {transcript_text[:110]}"
    )
