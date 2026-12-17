"""E7 — are reactive turns persisted to the conversation transcript?"""

import json

from probe import call

CONVERSATION = "projects/losoya-demo-1/locations/us/conversations/103HUpgTwVCQLa-KBIZZQpn_g"

status, body, _ = call("GET", f"{CONVERSATION}/messages", params={"pageSize": "50"})
messages = body.get("messages") or []
print(f"messages.list -> HTTP {status}, {len(messages)} message(s)")
for message in messages:
    print(
        f"  {message.get('createTime')}  {message.get('participantRole'):12s} "
        f"{json.dumps(message.get('content'))[:110]}"
    )

status, conversation, _ = call("GET", CONVERSATION)
print("\nconversation resource:")
print(json.dumps(conversation, indent=2)[:1200])
