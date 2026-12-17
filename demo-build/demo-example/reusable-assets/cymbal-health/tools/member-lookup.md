# Member lookup: a read-only bounded-record operation

> Legacy healthcare example material, retained for content review. These are
> optional examples, not standing requirements or a generic build procedure.

The Companion edition of `cx-agent-demo-console/library/tools/lookup_by_identifier.py`.
Mirrors `get_member_context`
(`demo-build/demo-example/03-build/live-companion/configure/tools-app/toolsets/cymbal_health_context/open_api_toolset/open_api_schema.yaml`).

- **Confirmation:** not required. Read-only; the tool never writes anything,
  so it carries no `confirmationRequirement` on the companion's
  `toolsetTools` wiring.
- **Gateway route:** `POST /api/v1/companion-tools/member-context` →
  `member_context` → `CompanionToolService.get_member_context`
  (`middleware/gateway/src/companion_gateway/companion_tools/routes.py`).
- **Fixture:** `demo-build/03-build/live-companion/configure/tools-app/fixtures/members.json`, one record per
  synthetic member (`MemberDirectory`,
  `middleware/gateway/src/companion_gateway/companion_tools/synthetic.py`).

## OpenAPI operation shape

Generic names; copy and rename `<subject>` for the package's own domain
noun (member, subscriber, patient).

```yaml
/api/v1/companion-tools/<subject>-context:
  post:
    operationId: get_<subject>_context
    summary: >-
      Look up a <subject>'s whole bounded record in one call (never invents
      facts).
    description: >-
      Look up the <subject>'s record — account, card, funds, and case facts
      in one call — by the identifier the caller states. Do not supply
      session_id; it is filled in automatically from the conversation.
      Call this whenever you need any account facts: one call returns
      everything, so no separate lookup per topic is needed. An unknown
      identifier returns status not_available — surface that, never invent
      facts.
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
              <subject>_id:
                type: string
                pattern: '<the package's identifier shape>'
    responses:
      '200':
        description: The <subject>'s bounded record (or a not_found/not_available status).
```

## What the response carries

`status: ok | not_found | not_available`, an `as_of` timestamp, and an
`items[]` array where each entry is labelled `fact`, `trend`,
`recommendation`, or `unavailable`
(`MemberContextResult`/`ToolResultItem`,
`middleware/gateway/src/companion_gateway/companion_tools/models.py`). The
package's `documentation-and-claims.yaml` and `fraud-and-suspension.yaml`
cards both depend on that labelling surviving into the fixture unchanged —
never collapse it into a flat list of strings.

`agent_action`, nullable, carries the one directive line the fixture writes
for this member — the tool's `guidance` analog (`demo-build/02-spec/README.md`).

## What replaces the CX identity-gate callback

CX's `identity-gate-enforcement.md` makes the gate happen by injecting a
reminder into the agent's own system instruction until a tool sets a state
flag — a mechanism that needs a CXAS agent's own inference loop to rewrite.
A Companion Agent has no such loop to reach into. The equivalent
enforcement point is entirely the `identity-pull-up-member` guidance card's
`condition`: it fires when the transcript shows an identifier plus an
account-shaped ask (`docs/requirements/provider-contract.md` REQ-B1), and
its action tells the human agent to confirm the match back before going
further.

This is weaker than CX's version in one specific way, and the register
should say so rather than assume parity: CX's callback runs in code the
build owns, so "was the gate enforced" is a fact you can test.
Whether the Companion's card fires at the right moment is evaluated inside
Google's own skill and is only checkable by running a real call and reading
the guidance feed back — `docs/requirements/provider-contract.md`'s own
REQ-B3 is flagged "weak — see Known but untested" for exactly this reason.
UAT on the twin (`simulations.md`) is not optional polish here; it's the
only way this gate gets verified at all.
