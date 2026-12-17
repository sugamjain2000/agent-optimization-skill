"""E3 — is a reactive answer gated on a skill config for AGENT_MESSAGE?

Same tools-free companion, same query, three skillConfigs shapes.
"""

import json

from probe import COMPANION_2, COMPANION_3, PROFILE_3, call, new_conversation, new_participant, reactive, reactive_answer

QUERY = "What documentation does a member need to substantiate an HSA claim?"

status, source, _ = call("GET", COMPANION_2)
guidance = source["skillConfigs"][0]["guidanceSkillConfig"]


def configure(skill_configs: list) -> None:
    status, body, _ = call(
        "PATCH", COMPANION_3, {"skillConfigs": skill_configs}, params={"updateMask": "skill_configs"}
    )
    events = [entry.get("skillTriggeringEvent") for entry in (body.get("skillConfigs") or [])]
    print(f"  configured -> HTTP {status}, events on the agent now: {events}")


def ask(label: str) -> None:
    conversation = new_conversation(PROFILE_3)
    agent = new_participant(conversation, "HUMAN_AGENT")
    status, body, elapsed = reactive(agent, QUERY)
    answer = reactive_answer(body)
    print(f"  {label}: HTTP {status} in {elapsed:.2f}s")
    print("  " + json.dumps(answer)[:1500])


print("\n### 1 · CUSTOMER_MESSAGE only (the pilot's shape)")
configure([{"skillTriggeringEvent": "CUSTOMER_MESSAGE", "guidanceSkillConfig": guidance}])
ask("reactive")

print("\n### 2 · CUSTOMER_MESSAGE + AGENT_MESSAGE")
configure(
    [
        {"skillTriggeringEvent": "CUSTOMER_MESSAGE", "guidanceSkillConfig": guidance},
        {"skillTriggeringEvent": "AGENT_MESSAGE", "guidanceSkillConfig": guidance},
    ]
)
ask("reactive")

print("\n### 3 · AGENT_MESSAGE only")
configure([{"skillTriggeringEvent": "AGENT_MESSAGE", "guidanceSkillConfig": guidance}])
ask("reactive")
