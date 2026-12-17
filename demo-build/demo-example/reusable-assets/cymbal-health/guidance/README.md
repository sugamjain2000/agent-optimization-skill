# Healthcare guidance examples

> Legacy healthcare example material, retained for content review. These are
> optional examples, not standing requirements or a generic build procedure.

Guidance-card modules, the Companion edition of `cx-agent-demo-console/library/instructions/`.
Each file is one entry of `companion-agent.yaml`'s `guidanceInstructions[]`
array (schema `companion_agent_v1`), copied and then filled with the
package's own condition wording — never with a fact.

## Why these aren't instruction text

A CXAS instruction module is a block of prose an LLM reads as its own system
prompt and then speaks from, verbatim in places (`voice.xml`'s exemplars) and
loosely elsewhere. A guidance card is structured data Google's own skill
evaluates against the live transcript: `condition` is the natural-language
trigger, `actions[].description` is what the card tells the **human agent**
to do next, and neither one is ever spoken by anything the Companion
controls (`demo-build/03-build/live-companion/README.md`; `docs/requirements/provider-contract.md`
REQ-A4: proactive guidance fires only on `END_USER` turns, because it is
written for the human agent reading it, not for a caller hearing it). Every
`actions[].description` in this folder is coaching text — what a good human
agent does next — never a line for anyone to read aloud.

## Shape

```yaml
- displayName: <short card title, shown to the human agent>
  displayDetails: <one sentence of what the card is for>
  condition: <the natural-language trigger Google's skill evaluates>
  actions:
  - description: <one instruction to the human agent — an action, not a line>
```

`demo-build/demo-example/03-build/live-companion/configure/versions/companion-agent-v1.yaml` is the reference shape this
folder's snippets are held to; `demo-build/03-build/live-companion/README.md` says the
supported schema is exactly `displayName`, `description`,
`overarchingGuidance`, and `guidanceInstructions` — nothing else round-trips,
and pushing an extra field fails closed instead of being silently dropped.

## Assembly

`overarchingGuidance` is written per package, one short paragraph, no facts
(`demo-build/02-spec/README.md`). `skillTriggeringEvent` stays
`CUSTOMER_MESSAGE`, the only value accepted by the current `CompanionSource`
and provider-sync schemas. An alternate triggering event requires implementation
support before it can be authored through this sync tool.

| File | Card | Fires on (register row) |
|---|---|---|
| `cold-open.yaml` | Cold open: greet before you pull anything up | the call starts, no member identified yet |
| `identity-pull-up-member.yaml` | Start of call: pull up the member | REQ-B1 |
| `clinical-boundary.yaml` | Clinical boundary: report, don't decide | a clinical question surfaces |
| `consequential-action-confirmation.yaml` | Confirm before a consequential action | REQ-C4 |
| `documentation-and-claims.yaml` | Claim documentation: what's missing | REQ-E2 (workflow toolset) |
| `fraud-and-suspension.yaml` | Suspension: report what the record says | US-11/US-12 (fraud, unsubstantiated-claim suspension) |
| `wrap-up-and-summary.yaml` | Wrap-up: summarize and check for a duplicate | REQ-B4 |

Each file's own note says which register row it fills and which tool it
points the human agent at. Fill `condition` and `actions[].description` from
the register when you copy a card; don't invent a trigger the register
doesn't have a row for.
