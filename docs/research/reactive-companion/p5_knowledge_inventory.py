"""P5 — what knowledge resources exist to point a companion at?"""

import json

import httpx

from probe import PARENT, PROJECT, call, show, token

# Dialogflow-side "agents" (the dataStoreAgent field wants .../agents/{id}).
for path in (f"{PARENT}/agents", f"{PARENT}/dataStoreAgents", f"projects/{PROJECT}/agent"):
    status, body, _ = call("GET", path)
    print(f"\nGET {path} -> {status}: {json.dumps(body)[:400]}")

# Discovery Engine data stores, global and us.
for location in ("global", "us"):
    url = (
        f"https://discoveryengine.googleapis.com/v1beta/projects/{PROJECT}"
        f"/locations/{location}/collections/default_collection/dataStores"
    )
    response = httpx.get(
        url,
        headers={"Authorization": f"Bearer {token()}", "x-goog-user-project": PROJECT},
        timeout=60,
    )
    body = response.json()
    stores = body.get("dataStores", [])
    print(f"\ndataStores[{location}] -> {response.status_code}, {len(stores)} store(s)")
    for store in stores:
        print(f"   {store.get('name')}\n     displayName={store.get('displayName')} "
              f"contentConfig={store.get('contentConfig')} solutions={store.get('solutionTypes')}")
