"""E0 — what the twin stack is configured with right now."""

from probe import COMPANION_2, PARENT, PROFILE_2, call, show

status, body, _ = call("GET", COMPANION_2)
show("companion agent 2", status, body)

status, body, _ = call("GET", PROFILE_2)
show("conversation profile 2", status, body)

status, body, _ = call("GET", f"{PARENT}/companionAgents")
show("companion agents in project", status, body)
