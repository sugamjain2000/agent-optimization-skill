"""E15 — corrected latency, with tools in play and across a multi-turn thread."""

import json

from probe import PROFILE_2, PROFILE_3, ask, new_conversation, new_participant

def run(label: str, profile: str, queries: list[str]) -> list[dict]:
    conversation = new_conversation(profile)
    agent = new_participant(conversation, "HUMAN_AGENT")
    print(f"\n### {label}  ({conversation.rsplit('/', 1)[-1]})")
    out = []
    for query in queries:
        result = ask(agent, query, timeout=120)
        out.append(result)
        text = (result.get("reactiveResponse") or {}).get("response") or ""
        tools = [
            (wrapper.get("toolCallInfo") or {}).get("toolCall", {}).get("toolDisplayName")
            for wrapper in (result.get("reactiveResponse") or {}).get("toolCalls") or []
        ]
        print(
            f"  submit {result.get('submit_seconds')}s | published +{result.get('published_after_seconds')}s"
            f" | seen +{result.get('observed_after_seconds')}s | tools={tools or '-'}"
        )
        print(f"     Q: {query}\n     A: {text[:180]}")
    return out

results = {
    "tools_on": run(
        "companion 2 — tools on",
        PROFILE_2,
        [
            "What is the policy on documentation for a suspended card?",
            "Pull up member M-4471982 and give me their card status.",
            "Thanks. Now summarise that in one line for the member.",
        ],
    ),
    "tools_off": run(
        "companion 3 — no tools",
        PROFILE_3,
        [
            "Write one friendly sentence confirming we received a member's documentation.",
            "Make it shorter.",
            "What did I ask you to write?",
        ],
    ),
}
with open("latency.json", "w") as handle:
    json.dump(results, handle, indent=2)
