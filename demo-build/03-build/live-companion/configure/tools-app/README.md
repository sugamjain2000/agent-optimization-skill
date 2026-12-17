# Default Companion tools app

This is a small CES app adapted from the existing Cymbal example. It exposes
one real, existing gateway operation: `probe_companion_identity` at
`POST /api/v1/companion-tools/identity-probe`.

The operation checks whether a session maps to an active call and returns
`mapped` plus `session_format`. It does not verify a customer's identity or
retrieve account data. This is a connection example, not a business workflow.
It needs a running live gateway, an active conversation and the existing tool
OIDC/session wiring. The selected endpoint is supplied through
[environments/](../environments).

| Source | Purpose |
|---|---|
| `app.json` | App metadata and root agent. |
| `agents/companion_tools_agent/` | Instruction and selected tool operations. |
| `toolsets/companion_context/` | OpenAPI toolset definition and endpoint schema. |

From the repository root, validate the source locally:

```sh
cxas --no-input lint --app-dir demo-build/03-build/live-companion/configure/tools-app
```

Add or replace operations from the demo's requirements. Keep each schema aligned
with an implemented endpoint; changing a display name does not create backend
behavior. Shared handlers remain in `middleware/`. The
[Cymbal app](../../../../demo-example/03-build/live-companion/configure/tools-app/README.md) retains
member lookup, duplicate-case, card preview and workflow examples.

Use [push and readback](../../push/README.md#push-the-tools-app) for delivery.
There is one shared push/readback implementation for this starter and the
existing Cymbal app; no per-demo script copy is required. Source checks are
local evidence only; this new app has not been provisioned or run in the cloud.
