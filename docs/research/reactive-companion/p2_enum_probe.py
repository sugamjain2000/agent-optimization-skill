"""P2 — brute-force the SkillTriggerEvent enum, and test JSON strictness."""

import json

from probe import COMPANION_3, call

status, body, _ = call("GET", COMPANION_3)
print("companion 3 skillConfigs after the unknown-field probes:")
print(json.dumps(body.get("skillConfigs"), indent=2)[:1500])

print("\n--- strictness: an invented TOP-LEVEL field, named in the mask ---")
status, body, _ = call(
    "PATCH", COMPANION_3, {"totallyMadeUpField": {"x": 1}}, params={"updateMask": "totallyMadeUpField"}
)
print(status, json.dumps(body)[:400])

print("\n--- SkillTriggerEvent enum, probed one value at a time ---")
CANDIDATES = [
    "SKILL_TRIGGER_EVENT_UNSPECIFIED",
    "CUSTOMER_MESSAGE",
    "AGENT_MESSAGE",
    "HUMAN_AGENT_MESSAGE",
    "END_USER_MESSAGE",
    "ANY_MESSAGE",
    "AGENT_QUERY",
    "REACTIVE_QUERY",
    "HUMAN_AGENT_QUERY",
    "MANUAL_QUERY",
    "MANUAL",
    "CONVERSATION_START",
    "CONVERSATION_END",
    "END_OF_CONVERSATION",
    "AGENT_REQUEST",
    "ON_DEMAND",
]
for value in CANDIDATES:
    status, body, _ = call(
        "PATCH",
        COMPANION_3,
        {"skillConfigs": [{"skillTriggeringEvent": value, "guidanceSkillConfig": {}}]},
        params={"updateMask": "skillConfigs"},
    )
    mark = "VALID  " if status == 200 else "invalid"
    print(f"  {mark} {value}")
