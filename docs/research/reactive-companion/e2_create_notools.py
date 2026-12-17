"""E2 — build a tools-free twin (companion 3 + profile 3) and ask it something.

Everything except cesToolSpecs/toolsetTools is copied byte-for-byte from
companion 2, so tools are the only variable.
"""

import json
import sys

from probe import COMPANION_2, PARENT, PROFILE_2, call, show

status, source, _ = call("GET", COMPANION_2)
if status != 200:
    show("read companion 2", status, source)
    sys.exit(1)

status, created, _ = call("POST", f"{PARENT}/companionAgents", {"displayName": "Reactive-only Copilot 3 (no tools)"})
show("create empty shell", status, created)
if status != 200:
    sys.exit(1)
companion3 = str(created["name"])

status, body, _ = call(
    "PATCH",
    companion3,
    {
        "displayName": "Reactive-only Copilot 3 (no tools)",
        "description": "Spike: companion 2 with every tool stripped. Tests whether the reactive agent answers with no tool results to ground on.",
    },
    params={"updateMask": "displayName,description"},
)
show("patch identity", status, {"displayName": body.get("displayName")})

status, body, _ = call(
    "PATCH",
    companion3,
    {"skillConfigs": source["skillConfigs"]},
    params={"updateMask": "skillConfigs"},
)
show(
    "patch skillConfigs",
    status,
    {
        "skillConfigs?": bool(body.get("skillConfigs")),
        "cesToolSpecs?": bool(body.get("cesToolSpecs")),
        "toolsetTools?": bool(body.get("toolsetTools")),
    },
)

status, verify, _ = call("GET", companion3)
print("\nVERIFY after create+patch:")
print(json.dumps({k: (v if not isinstance(v, list) else f"<{len(v)} entries>") for k, v in verify.items()}, indent=2))

status, source_profile, _ = call("GET", PROFILE_2)
profile_body = {
    "displayName": "reactive-copilot-3",
    "languageCode": "en-US",
    "humanAgentAssistantConfig": {
        "humanAgentSuggestionConfig": {"companionAgent": companion3},
    },
}
status, profile, _ = call("POST", f"{PARENT}/conversationProfiles", profile_body)
show("create profile 3 (no notification topics at all)", status, profile)

print("\nWRITE THESE DOWN:")
print("companion3 =", companion3)
print("profile3   =", profile.get("name"))
