---
type: Concept
description: What causes the Companion Agent to produce suggestions — the trigger events, and why nothing fires before someone speaks.
---

# What triggers Companion Agent suggestions

Suggestions and tool calls are consequences of conversation, not something a desktop
requests on demand. This covers the trigger events a guidance instruction can condition
on, the gap they leave at the start of a call, and the injected-event path that closes it.

## The triggers

A guidance's `instructionSource.triggerEvent` takes one of six values:

| Value | Fires when |
| :--- | :--- |
| `CUSTOMER_MESSAGE` | the member said something |
| `AGENT_MESSAGE` | the agent said something |
| `END_OF_UTTERANCE` | a turn completed |
| `TOOL_CALL_COMPLETION` | another tool finished, allowing chains |
| `MANUAL_CALL` | the agent invoked it |
| `TRIGGER_EVENT_UNSPECIFIED` | — |

⚠️ **There is no conversation-started trigger.** Four of the six require an utterance, one
requires a prior tool, one requires an agent click. A call that has just connected has
produced none of them, so the panel is empty until somebody speaks.

This is the constraint that shapes a demo. "The assistant already looked this up before the
agent said hello" is not reachable from the trigger set alone.

## Injecting an event

`AnalyzeContentRequest` carries `eventInput` alongside `textInput`:

```js
eventInput: {
  name: "customer_joined",
  parameters: { memberId: "M-0000", claimId: "C-1042" },
  languageCode: "en-US"
}
```

A named event is a real AnalyzeContent call, so it reaches suggestion generation without
putting a synthetic line in the transcript. `parameters` carry the context a tool needs —
member and claim identifiers — which a conversation that has not happened yet cannot supply.

The pattern is: telephony signals the call connected, the desktop dispatches
`analyze-content-requested` with that `eventInput`, and a guidance instruction conditioned
on the event calls the tool. The panel is populated before the first word.

> ⚠️ Which `triggerEvent` an `eventInput` surfaces as on the guidance side is unconfirmed.
> It may land as `MANUAL_CALL`, or CES may classify it outside the client-visible enum.
> This determines what the condition is written against — confirm before designing on it.

## Tool execution is server-side

The UI module never runs a tool. The companion agent evaluates its instructions against the
conversation and calls the tool itself; the result arrives attached to a suggestion. Two
tool-definition settings govern how that surfaces:

- `confirmationRequirement: REQUIRED` — the agent must approve before it runs, expressed as
  `toolCall.state: "NEEDS_CONFIRMATION"`
- `suggestionBehavior: RUN_SILENTLY` — it runs without surfacing a suggestion at all

⚠️ **Approval is a property of the tool, configured up front** — not a runtime decision, and
not available for anything that is not a tool. A generic approval gate with risk tiers has no
representation.

## Related
- [ui-module-payloads.md](ui-module-payloads.md) — the shapes a triggered response comes back in.
- [tools.md](tools.md) — tool call shapes, states, and what makes a card render.
- [event-catalog.md](event-catalog.md) — every event on the bus, with direction.
