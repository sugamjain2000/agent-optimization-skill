# Card action: a confirm-gated write

> Legacy healthcare example material, retained for content review. These are
> optional examples, not standing requirements or a generic build procedure.

The Companion edition of `cx-agent-demo-console/library/instructions/consequential.xml`
turned into a tool pattern, since the confirm gate here is a platform
mechanic, not an instruction. Mirrors `order_new_card`
(`demo-build/demo-example/03-build/live-companion/configure/tools-app/toolsets/cymbal_health_context/open_api_toolset/open_api_schema.yaml`).

- **Confirmation:** required. The operation is wired on the companion's own
  `toolsetTools` entry with `confirmationRequirement: REQUIRED` — **not** a
  field in the OpenAPI schema itself. This is set where the companion agent
  attaches the toolset, the same place `demo-build/demo-example/03-build/live-companion/configure/tools-app/README.md`'s
  "Not done here" patch bodies repoint tool wiring; it is not visible by
  reading the schema file alone. When a tool needs the gate, say so in the
  register and confirm it live — `docs/requirements/provider-contract.md`
  REQ-C4: "WHEN a tool's `confirmationRequirement` is `REQUIRED`, the
  `toolCall` SHALL arrive with `state: NEEDS_CONFIRMATION` and no result."
- **Gateway route:** `POST /api/v1/companion-tools/order-new-card` →
  `order_new_card` → `CompanionToolService.order_new_card`
  (`middleware/gateway/src/companion_gateway/companion_tools/routes.py`).
- **Fixture:** `demo-build/03-build/live-companion/configure/tools-app/fixtures/members.json`, the same record
  `member-lookup.md` reads — the preview draws on-file details (address,
  card reference) from the member's own fixture entry, never a second one.

## OpenAPI operation shape

```yaml
/api/v1/companion-tools/<action>:
  post:
    operationId: <action>
    summary: >-
      Pre-fill a preview-only <action> proposal for the <subject> (performs
      NO write).
    description: >-
      Pre-fill a preview-only proposal, drawn from the record. Returns a
      pre-filled proposal with status "preview". This performs NO write —
      it prepares a one-click action the agent reviews and confirms. Offer
      it only when the <subject> actually needs it; never state that it was
      done.
    parameters:
      - name: X-CES-Session-Id
        in: header
        required: true
        schema: { type: string, minLength: 5, maxLength: 512 }
        x-ces-session-context: $context.session_id
    requestBody:
      required: true
      content:
        application/json:
          schema:
            type: object
            additionalProperties: false
            required: [<subject>_id]
            properties:
              <subject>_id: { type: string }
              approval_reference: { type: string }
    responses:
      '200':
        description: The pre-filled, preview-only proposal.
```

## How the gate actually runs

1. The proactive card fires and CES proposes the operation. Because the
   toolset entry marks it `REQUIRED`, the `toolCall` the human agent sees
   arrives `NEEDS_CONFIRMATION` with **no result** — the operation has not
   run at all; the card shows the proposed input and display fields, not an
   execution outcome.
2. The `consequential-action-confirmation` guidance card's action tells the
   human agent to read the preview back and get a yes.
3. The human agent approves in the cockpit; the gateway's own confirm gate
   (`POST /api/v1/kit/gate`) is what turns the approval into the
   `CONFIRM` the provider executes
   (`docs/requirements/provider-contract.md`
   `confirm-suggestion-input-executes-pending-tool`, UIM-45).
4. The result publishes to the same feed as a completed tool call. The
   guidance card's second action — report only what the result returned —
   is what stops the human agent from saying "done" a beat early.

## Never write the result into the description

The description above says the action is "preview-only" and "performs NO
write" as a statement about the tool, never a promise about what happened
this call — that stays in `agent_action` on the response, sourced from the
fixture. A description that says what the action *will* do for *this*
member breaks `demo-build/02-spec/README.md` the same way a hard-coded
CX tool description would.
