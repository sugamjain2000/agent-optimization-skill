"""P4 — re-probe SkillConfig fields with skill_triggering_event set, so the
wrong-type check is actually reached."""

from probe import COMPANION_3, call

for field in (
    "reactiveSkillConfig",
    "reactiveConfig",
    "knowledgeSkillConfig",
    "summarizationSkillConfig",
    "toolSkillConfig",
    "workflowSkillConfig",
    "enabled",
    "displayName",
    "agentQuerySkillConfig",
    "chatSkillConfig",
):
    status, response, _ = call(
        "PATCH",
        COMPANION_3,
        {"skillConfigs": [{"skillTriggeringEvent": "CUSTOMER_MESSAGE", field: 12345}]},
        params={"updateMask": "skill_configs"},
    )
    message = response.get("error", {}).get("message", "") if status != 200 else ""
    if status == 200:
        print(f"  absent   skillConfigs[].{field}")
    else:
        proto = message.split("(", 1)[-1].split(")", 1)[0] if "(" in message else message[:110]
        print(f"  EXISTS   skillConfigs[].{field:26s} {proto}")
