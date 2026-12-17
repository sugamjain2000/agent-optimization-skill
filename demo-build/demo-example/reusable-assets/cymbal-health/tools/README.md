# Healthcare tool patterns

> Legacy healthcare example material, retained for content review. These are
> optional examples, not standing requirements or a generic build procedure.

Companion tool patterns, the edition of `cx-agent-demo-console/library/tools/`
built for a Companion Agent's tools app instead of a CXAS agent's Python
functions. Each pattern is an OpenAPI operation, mirroring the shape
`demo-build/demo-example/03-build/live-companion/configure/tools-app/toolsets/*/open_api_toolset/open_api_schema.yaml`
already runs, plus the gateway route it calls, the confirmation flag, and the
fixture it reads.

## Why the shape changed

A CX tool is a Python function CXAS calls in-process; its contract is a dict
in, a dict out, described in `_template.py`. A Companion tool is an HTTP
operation CES calls over the network against the tools app's own CES
endpoint (`docs/requirements/provider-contract.md` REQ-C1), described by an
OpenAPI schema and answered by a FastAPI route in
`middleware/gateway/src/companion_gateway/companion_tools/routes.py`. Four
things every pattern below states, because all four are decided in
different files:

| What | Where it's decided |
|---|---|
| The operation's request/response shape | the OpenAPI schema, `demo-build/demo-example/03-build/live-companion/configure/tools-app/toolsets/*/open_api_toolset/open_api_schema.yaml` |
| The route it calls | `middleware/gateway/src/companion_gateway/companion_tools/routes.py`, dispatching to `CompanionToolService` |
| Whether it needs a yes first | the companion's own `toolsetTools` wiring (`confirmationRequirement: REQUIRED`/`NOT_REQUIRED`), not the OpenAPI schema — see `card-action-confirm-gated.md` |
| What it returns | the package's fixture, `demo-build/03-build/live-companion/configure/tools-app/fixtures/*.json` |

Every operation here carries the same session header CES injects at the
transport layer, `X-CES-Session-Id` with `x-ces-session-context:
$context.session_id` — declare it `required: true` on any operation that
needs the call attributed, or it 422s silently
(`docs/requirements/provider-contract.md` REQ-E2). This is the one platform
mechanic every pattern in this folder depends on; confirm it against a real
push before relying on it, the same caution the CX library gives its own
callback registration shape.

## Patterns

| File | Companion operation | Confirmation |
|---|---|---|
| `member-lookup.md` | `get_member_context` | not required — read-only |
| `card-action-confirm-gated.md` | `order_new_card` | required |
| `claim-documentation-sop.md` | `start_workflow` / `advance_workflow` / `capture_workflow_step` / `complete_workflow` | not required — the read-back is the confirmation card above it |
| `duplicate-case-check.md` | `find_duplicate_cases` | not required — preview-only, never merges |

## Testing and behavior references

The existing implementation tests live in
`middleware/gateway/tests/test_companion_tools_service.py`. The member lookup
requires an exact fixture match; an unknown member ID returns `not_available`.

The former caller-detail, identity-gating, multiple-intent and emotion notes
now live in [Companion behavior references](../../../../../docs/reference/companion-behavior).
Review those notes against the current contracts before adapting an example.
