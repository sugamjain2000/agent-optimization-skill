---
type: Reference
description: Canonical Companion event contract and its boundary with Google UI module payloads.
---

# Companion wire contracts

There are two distinct contracts. The Kit consumes ordered, privacy-safe
`companion_event_v1` events. Its Google UI module adapter projects that state
into the module's `AnalyzeContent` response shapes. Neither is a raw provider
payload pass-through.

The old version of this document described `companion_agent_workflows`,
`workflowUpdated`, `gatePending` and other invented mappings that do not match
the shipped Kit. Those examples have been removed; Git history retains them.
Use the contracts and implementation below.

## Canonical browser events

[types.ts](../src/core/types.ts) owns the TypeScript payload union. The
[Python event models](../../gateway/src/companion_gateway/events/models.py) mirror
it. The [event contract](../../../docs/reference/event-contract.md) describes envelope,
identity, delivery, normalization and privacy semantics. Route request/response
schemas come from the Console's generated OpenAPI, not this event union.

Every envelope has `schemaVersion: "companion_event_v1"`, `eventId`,
`conversationId`, `sequence`, `occurredAt`, `kind` and `payload`. The canonical
reducer orders by sequence and deduplicates delivery identities. It switches on
`payload.type`; the `kind` is coarse routing metadata.

| Payload | State behavior |
|---|---|
| `proactive_guidance` | Retained guidance keyed by delivery and semantic identity. |
| `workflow_state` | Reconcile the gateway-owned workflow snapshot, including steps and collected variables. |
| `blackboard_update` | Merge explicitly supplied variable values. |
| `tool_execution` | Latest execution state by execution identity; terminal states clear the matching pending gate. |
| `gate_pending` | Store the pending gate with its explicit execution identity. |
| `operator_inquiry` | Append the operator question and associate its operation. |
| `operation_update` | Update the associated submitted/waiting/completed/failed operation. |
| `companion_message` | Append the correlated reactive answer, including supplied citation parts. |
| `smart_reply` | Replace the reply batch. An explicit empty canonical batch clears it; an omitted provider field is not a clear command. |
| `sentiment` | Replace the sentiment value. |
| `companion_status` | Append a typed notice; seek reconstructs notice history from the selected prefix. |
| `summary` | Replace the recorded section map. |

The [canonical reducer](../src/core/canonical-reducer.ts) is the executable
reference for those rules. Live transport adapters and Replay use the same
canonical state semantics. Playback reconstructs an immutable event prefix and
does not issue live requests.

## Google UI module projection

[analyze-content-adapter.ts](../src/uim/analyze-content-adapter.ts) owns the
projection. The [saved module reference](../../../docs/reference/google-ui-modules/README.md) records
its source-confirmed fields and observed rendering behavior. In particular:

- Guidance and reactive answers live under
  `humanAgentSuggestionResults[].generateCompanionSuggestionsResponse.companionSuggestion`.
- `suggestedAction` and `suggestedReply` are scalar strings.
- Each tool entry nests `toolCallInfo.toolCall` and an optional
  `toolCallInfo.toolCallResult`; execution results are not new values of the
  Google confirmation-state enum.
- The module accepts `workflowState`, including `steps[].details` and
  `stepVariables`. In this integration the gateway originates workflow state;
  a renderer's ability to accept it does not establish provider emission.
- Reactive requests and responses correlate by nonce. Citation display uses
  supplied grounding chunks and supported spans; absent citations stay absent.
- The host supplements canonical fields the Companion module does not draw,
  including sentiment and typed status notices.

The machine-derived [shape reference](../../../docs/reference/google-ui-modules/shape-reference.md),
current [provider contract](../../../docs/requirements/provider-contract.md) and
later live corrections take precedence over older examples in research notes.
Google's CDN path is mutable; rerun real-component acceptance when its bytes
change. Never translate an unknown provider field by guessing from a name.
