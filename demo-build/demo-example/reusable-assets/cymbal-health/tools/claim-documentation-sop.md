# Claim documentation SOP: start / advance / capture / complete

> Legacy healthcare example material, retained for content review. These are
> optional examples, not standing requirements or a generic build procedure.

New in the Companion edition — the CX library has no stepper pattern,
because a CXAS agent runs its own taskflow instead of driving an external
step machine. Mirrors the four workflow operations in
`demo-build/demo-example/03-build/live-companion/configure/tools-app/toolsets/cymbal_health_workflows/open_api_toolset/open_api_schema.yaml`.

- **Confirmation:** not required on any of the four operations. The SOP's
  own read-back is the `documentation-and-claims` guidance card's job, not
  a platform confirmation gate — nothing here mutates a member's record;
  it advances a step tracker on the call's own event log.
- **Gateway routes:** `POST /api/v1/companion-tools/start-workflow`,
  `/advance-workflow`, `/capture-step`, `/complete-workflow`, each
  dispatching to the matching `CompanionToolService` method
  (`middleware/gateway/src/companion_gateway/companion_tools/routes.py`).
  These four are the one place in this folder where the session header is
  optional rather than required — the routes fall back to the call
  currently in progress when it's missing or unresolvable (see the
  routes' own comment on why a hard 422 would shut that fallback out).
- **Fixture:** `demo-build/03-build/live-companion/configure/tools-app/fixtures/sops.json`, one entry per SOP —
  `workflow_ref`, ordered `steps[]`, each with a `step_ref`, a
  `step_title`, a `description`, and `required_variables[]`
  (`SopCatalog`, `middleware/gateway/src/companion_gateway/companion_tools/sops.py`).
  The catalog carries no member data; only deterministic step content.

## OpenAPI operation shapes

```yaml
/api/v1/companion-tools/start-workflow:
  post:
    operationId: start_workflow
    summary: Start a guided SOP for the active call.
    requestBody:
      content:
        application/json:
          schema:
            type: object
            required: [workflow_ref]
            properties:
              workflow_ref:
                type: string
                enum: [<one entry per SOP in this package's fixtures/sops.json>]
              seed_variables: { type: object, additionalProperties: { type: string } }

/api/v1/companion-tools/advance-workflow:
  post:
    operationId: advance_workflow
    summary: >-
      Advance past the step just finished, capturing any required
      variables. Key them by the previous result's
      active_step_required_variables for that step.
    requestBody:
      content:
        application/json:
          schema:
            type: object
            required: [workflow_ref, completed_step_ref]
            properties:
              workflow_ref: { type: string }
              completed_step_ref: { type: string }
              captured_variables: { type: object, additionalProperties: { type: string } }

/api/v1/companion-tools/capture-step:
  post:
    operationId: capture_workflow_step
    summary: Submit one typed value for the active step; the server runs the advance gate.
    requestBody:
      content:
        application/json:
          schema:
            type: object
            required: [workflow_ref, step_ref, variable_key, variable_value]

/api/v1/companion-tools/complete-workflow:
  post:
    operationId: complete_workflow
    summary: >-
      Close the SOP early. Pass the last step actually finished; every
      later step records as not started.
```

Every response is one `WorkflowToolResult`: `status`
(`started|advanced|completed|not_found|blocked|disabled`),
`active_step_ref`, `active_step_title`, `remaining_steps`, and — on a
blocked result — `validation_error` naming what was missing. `blocked`
means call `advance_workflow` again with the same keys filled in; it is not
a failure the agent needs to explain away.

## What replaces CX's multi-intent tracking here

`captured_variables` is a real, Companion-native place to carry a fact
across steps without re-asking — the one spot in this library where a
mechanism actually does what CX's `update_todo` callback did, scoped to one
running SOP instead of the whole call. It does not generalize past the SOP:
a fact the caller gives outside a workflow step still has nowhere to be
written back for later re-surfacing (`tools/README.md`'s note on
`caller-details.md` and `multi-intent.md`).
