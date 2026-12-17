"""P6 — exactly which fields survive POST .../companionAgents?"""

import json

from probe import COMPANION_2, PARENT, call

status, source, _ = call("GET", COMPANION_2)
body = {
    "displayName": "Create-body probe (delete me)",
    "description": "Testing which create-body fields survive.",
    "skillConfigs": source["skillConfigs"],
    "cesToolSpecs": source["cesToolSpecs"],
    "toolsetTools": source["toolsetTools"],
}
status, created, _ = call("POST", f"{PARENT}/companionAgents", body)
print("POST ->", status)
print("returned keys:", sorted(created.keys()))

name = created.get("name")
status, fetched, _ = call("GET", name)
print("\nGET after create ->", status)
print(json.dumps({key: (f"<{len(value)} entries>" if isinstance(value, list) else value)
                  for key, value in fetched.items()}, indent=2)[:900])

# Two skill configs at once — the shape that 400'd earlier. Capture the message.
status, error, _ = call(
    "PATCH",
    name,
    {"skillConfigs": [
        {"skillTriggeringEvent": "CUSTOMER_MESSAGE", "guidanceSkillConfig": source["skillConfigs"][0]["guidanceSkillConfig"]},
        {"skillTriggeringEvent": "AGENT_MESSAGE", "guidanceSkillConfig": source["skillConfigs"][0]["guidanceSkillConfig"]},
    ]},
    params={"updateMask": "skill_configs"},
)
print("\ntwo skillConfigs ->", status, json.dumps(error.get("error", {}).get("message"))[:300])

status, _, _ = call("DELETE", name)
print("\nDELETE ->", status)
