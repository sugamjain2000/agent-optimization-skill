# Cymbal Health tools app

This CES app exposes the gateway's OpenAPI operations for member lookup, card
replacement, duplicate-case checks and guided procedures. Its synthetic data
lives in [fixtures/](fixtures). Shared endpoint implementations remain in
`middleware/gateway/src/companion_gateway/companion_tools/`.

| Content | Purpose |
|---|---|
| `app.json`, `agents/` | App metadata, root agent and instructions. |
| `toolsets/` | OpenAPI contracts for the gateway operations. |
| `fixtures/members.json` | Member facts returned by the example tools. |
| `fixtures/sops.json` | Workflow definitions and required steps. |

OpenAPI toolsets use service-agent OIDC authentication. Each applicable operation
carries the CES session header so the gateway can associate it with the active
conversation. Confirmation requirements belong to Companion tool bindings.
See the [provider contract](../../../../../../docs/requirements/provider-contract.md)
for the exact runtime interfaces.

Validate locally from the repository root:

```sh
cxas --no-input lint --app-dir demo-build/demo-example/03-build/live-companion/configure/tools-app
```

Use the shared [push and readback instructions](../../push/README.md), selecting
this app and its sibling `environments/` explicitly. Configure a running gateway
and the required live bindings before attempting a real tool call.
