"""P3 — enumerate nested proto fields with a wrong-type detector.

Unknown nested fields are silently dropped (200). A field that *exists* but
gets the wrong JSON type returns 400 naming its proto type. So sending a bare
number where a candidate field would live is a positive existence test.
"""

from probe import COMPANION_3, call


def exists(body: dict, mask: str, label: str) -> None:
    status, response, _ = call("PATCH", COMPANION_3, body, params={"updateMask": mask})
    message = response.get("error", {}).get("message", "") if status != 200 else ""
    if status == 200:
        print(f"  absent   {label}")
    else:
        proto = message.split("(", 1)[-1].split(")", 1)[0] if "(" in message else message[:90]
        print(f"  EXISTS   {label:34s} {proto}")


print("CompanionAgent.SkillConfig fields:")
for field in (
    "guidanceSkillConfig",
    "reactiveSkillConfig",
    "reactiveConfig",
    "knowledgeSkillConfig",
    "summarizationSkillConfig",
    "toolSkillConfig",
    "workflowSkillConfig",
    "skillTriggeringEvent",
    "enabled",
    "displayName",
):
    exists({"skillConfigs": [{field: 12345}]}, "skill_configs", f"skillConfigs[].{field}")

print("\nCompanionAgent.SkillConfig.GuidanceSkillConfig fields:")
for field in (
    "guidanceInstructions",
    "overarchingGuidance",
    "dataStoreAgent",
    "dataStoreAgents",
    "knowledgeConnectionSettings",
    "generators",
    "model",
    "modelConfig",
    "languageCode",
    "reactiveEnabled",
    "proactiveEnabled",
):
    exists(
        {"skillConfigs": [{"skillTriggeringEvent": "CUSTOMER_MESSAGE", "guidanceSkillConfig": {field: 12345}}]},
        "skill_configs",
        f"guidanceSkillConfig.{field}",
    )

print("\nCompanionAgent top-level (via mask-named specs):")
for field, mask in (
    ("cesAppSpecs", "ces_app_specs"),
    ("cesWorkflowSpecs", "ces_workflow_specs"),
    ("companionAgentWorkflowSpecs", "companion_agent_workflow_specs"),
):
    exists({field: 12345}, mask, field)
