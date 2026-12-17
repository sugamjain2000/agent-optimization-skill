# Where the tools app is pushed

This folder holds environment target metadata (`app` resource and `server_url`
HTTPS endpoint) for the CES tools app under `../tools-app/`.

Copy [dev.example.json](dev.example.json) to `dev.json` and replace:

| Field | Meaning |
|---|---|
| `app` | The exact CES app resource to update (`projects/*/locations/*/apps/*`). |
| `server_url` | The HTTPS endpoint serving the OpenAPI routes. A local run needs an externally reachable tunnel. |

After pushing the CES app via `cxas push`, verify schema bindings and live
stateless tool execution with **`companion-sdk`**:

```sh
uv run --project ~/Projects/tooling/companion-sdk companion doctor \
  --companion-yaml ../versions/companion-agent-v1.yaml \
  --profile projects/PROJECT_ID/locations/LOCATION/conversationProfiles/PROFILE_ID

uv run --project ~/Projects/tooling/companion-sdk companion tools test \
  --companion-yaml ../versions/companion-agent-v1.yaml \
  --tool <tool_name> --args '{...}'
```
