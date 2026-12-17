"""P1 — cheap surface probes: what methods and fields does this API admit?"""

from probe import COMPANION_3, PARENT, PROFILE_3, call, new_conversation, new_participant, show

conversation = new_conversation(PROFILE_3)
agent = new_participant(conversation, "HUMAN_AGENT")
print("conversation:", conversation, "\nagent:", agent)

# Is there a dedicated reactive RPC hiding behind the response type name?
for path in (
    f"{agent}:generateCompanionSuggestions",
    f"{conversation}/suggestions:generateCompanionSuggestions",
    f"{conversation}:generateCompanionSuggestions",
    f"{agent}:suggestCompanionSuggestions",
):
    status, body, _ = call("POST", path, {"query": "hello"})
    message = body.get("error", {}).get("message", "")
    print(f"\n{path.rsplit('/', 1)[-1]:45s} -> {status}  {message[:160]}")

# Enum probe: what skill triggering events exist?
status, body, _ = call(
    "PATCH",
    COMPANION_3,
    {"skillConfigs": [{"skillTriggeringEvent": "NOT_A_REAL_EVENT", "guidanceSkillConfig": {}}]},
    params={"updateMask": "skillConfigs"},
)
show("bogus skillTriggeringEvent", status, body)

# Unknown-field probe: which skill config types are known to the proto?
for field in ("reactiveSkillConfig", "knowledgeSkillConfig", "summarizationSkillConfig", "toolSkillConfig"):
    status, body, _ = call(
        "PATCH",
        COMPANION_3,
        {"skillConfigs": [{"skillTriggeringEvent": "CUSTOMER_MESSAGE", field: {}}]},
        params={"updateMask": "skillConfigs"},
    )
    message = body.get("error", {}).get("message", "") if status != 200 else "ACCEPTED"
    print(f"\nskillConfigs[0].{field:28s} -> {status}  {message[:200]}")
