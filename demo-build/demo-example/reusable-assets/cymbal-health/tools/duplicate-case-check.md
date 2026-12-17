# Duplicate case check: preview-only, never merges

> Legacy healthcare example material, retained for content review. These are
> optional examples, not standing requirements or a generic build procedure.

New in the Companion edition — the CX library's closest relative is
`prepare_handoff.py`, but this pattern checks *before* creating something
rather than packaging a transfer. Mirrors `find_duplicate_cases`
(`demo-build/demo-example/03-build/live-companion/configure/tools-app/toolsets/cymbal_health_context/open_api_toolset/open_api_schema.yaml`).

- **Confirmation:** not required. The operation only reads and returns
  matches; it never merges or creates a case, which the response schema
  states as a fixed fact (`preview_only: true`, no other value accepted).
- **Gateway route:** `POST /api/v1/companion-tools/find-duplicate-cases` →
  `find_duplicate_cases` → `CompanionToolService.find_duplicate_cases`
  (`middleware/gateway/src/companion_gateway/companion_tools/routes.py`).
- **Fixture:** `demo-build/03-build/live-companion/configure/tools-app/fixtures/members.json`, each member's
  `case_history[]` — `case_ref`, `summary`, `keywords[]`, `status`
  (`MemberDirectory`, `middleware/gateway/src/companion_gateway/companion_tools/synthetic.py`).

## OpenAPI operation shape

```yaml
/api/v1/companion-tools/find-duplicate-cases:
  post:
    operationId: find_duplicate_cases
    summary: >-
      Surface prior cases whose topic overlaps a wrap-up summary
      (preview-only; never merges).
    description: >-
      At wrap-up, before proposing a new case, check whether the <subject>
      already has a prior case on the same topic. Returns any matching
      prior cases (preview-only — never merges or creates anything). If a
      match comes back, surface it so the agent can link to the existing
      case instead of creating a duplicate.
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
            required: [<subject>_id, summary]
            properties:
              <subject>_id: { type: string }
              summary: { type: string, minLength: 1, maxLength: 4000 }
    responses:
      '200':
        description: Matching prior cases (possibly none).
```

## Where this sits in the call

This is the tool the `wrap-up-and-summary` guidance card's second action
points at: the card fires once the call sounds resolved, and its action
tells the human agent to check for a duplicate before proposing a new
case, never after. A package whose brief has no case-creation use case has
no reason to wire this tool — drop it and the corresponding action, and say
so in the register rather than leaving a dead reference.
