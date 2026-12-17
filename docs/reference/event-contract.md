# The `companion_event_v1` browser event contract

**The canonical contract is the kit's.** `@gecx/companion-kit` defines
`companion_event_v1` (`middleware/client/src/core/types.ts`, with semantics in
`middleware/client/docs/wire-protocol.md`); this backend is its reference
server and this document describes how the console serves and consumes it,
plus the console's `host.*` extension payloads (the appendix). The
Pydantic mirror is `middleware/gateway/src/companion_gateway/events/models.py`; the generated
browser schema (`npm run api:generate`) supplies **route types only** —
event payload types come from the kit. The retired `console_event_v1`
lives in git history.

The backend normalizes every provider emission — synchronous analysis
responses, Pub/Sub pull messages, and voice BiDi responses — into these
events; the UI consumes only these events and never raw provider
payloads. Provider schema semantics live in `docs/requirements/provider-contract.md` and
`docs/reference/google-ui-modules/`. Normalizer code never guesses.

## Envelope

Every event shares one envelope, camelCase on the wire:

| Field | Meaning |
|---|---|
| `schemaVersion` | Always `companion_event_v1`. A breaking change mints v2; v1 is never mutated incompatibly. |
| `eventId` | Opaque delivery identity, unique per event. Consumers dedupe on it. |
| `conversationId` | Opaque application identifier — never a provider resource name. |
| `sequence` | Per-conversation, contiguous, starting at 1. The ordering authority. |
| `occurredAt` | Server timestamp. Display only; ordering always uses `sequence`. |
| `kind` | Coarse routing (kit kinds plus `host.*`/`custom.*`). Consumers switch on `payload.type`. |
| `payload` | The kit's discriminated union on `payload.type`, plus host extensions. |

## Delivery

- One same-origin stream per conversation delivers events in `sequence`
  order, plus a replay endpoint
  (`GET /api/demo/conversations/{id}/events?afterSequence=N`) for catch-up
  — the kit client's `afterSequence` cursor.
- Consumers resume incrementally from their last seen sequence. Re-fetching
  the full log every tick is a defect (the source portal did this — O(n²)
  traffic).
- Delivery is at-least-once. Events are immutable once emitted; a repeated
  `eventId` is the same event and is dropped (the kit reducer does this).
- A sequence gap means missed delivery: re-replay from the last contiguous
  sequence. Never render across a known gap.
- The Google UI module does **not** consume this contract — it has its own:
  the Socket.IO notifier under `/api/v1/uim`, which relays the decoded
  provider payload verbatim because that is what Google's connector parses
  (see [uim-transport.md](uim-transport.md)). The two deliveries share one
  ingress commit; this typed contract remains the only thing the React host
  and custom frontends consume.

## Identity model

Three identities do different jobs:

- **`eventId` / `sequence`** — delivery. Dedup and ordering.
- **`contentId`** (on guidance) — semantic content, a hash of the
  normalized content. Two guidance events with the same `contentId` say
  the same thing; the kit reducer dedupes the guidance feed on it.
- **`guidanceId`** — provider delivery identity. The same content
  re-emitted for a new trigger gets a new `guidanceId` but the same
  `contentId`.
- **`messageId`** additionally correlates translations to their source
  turns (A4): `translations` state is keyed by it, latest-wins on
  re-emission; a turn present without its translation renders as pending.

## Consumption map (kind → payload.type → where it renders)

Assist surfaces fold through the kit reducer; the host folds chrome from
the same stream (`frontend/src/state/conversationState.ts`).

| `kind` | `payload.type` | Owner | Renders |
|---|---|---|---|
| `conversation.state` | `conversation_state` | host chrome | Lifecycle: `starting → active_text \| active_voice → ending → ended`, or `failed` + `failureCode`. |
| `participant.media` | `participant_media` | host chrome | Voice stream state per `CALLER`/`ADVOCATE`. |
| `message.upsert` | `human_message` | host chrome | One transcript turn (`authorRole`: `end_user`/`human_agent`; UI: Caller/Agent). The kit deliberately no-ops it. |
| `message.upsert` | `companion_message` | kit (`reactiveThread`) | Reactive answer: `parts` (`text` \| `citation`), optional `toolExecutions`, `operationId`. |
| `companion.surface.upsert` | `proactive_guidance` | kit (`guidances`) | Guidance card: title, `suggestedAction.guideline`, `suggestedReply.text`, instruction source, knowledge sources exactly as the wire grounds them (no provenance metadata exists — G13), suggested questions, tool rows. |
| `companion.surface.upsert` | `companion_status` | kit (`statuses`) | Typed degradation, each state rendered distinctly. |
| `companion.surface.upsert` | `smart_reply` | kit (`smartReplies`) | Reply candidates `{replyId, text}`; batch replaces batch, including an explicit empty canonical batch to clear replies. An omitted provider delivery is not a clear. |
| `companion.surface.upsert` | `sentiment` | kit (`sentiment`) | Score −1..1 + `POSITIVE/NEUTRAL/NEGATIVE`. |
| `companion.surface.upsert` | `summary` | kit (`summary`) | Sections record; names come from the configured generator. |
| `companion.surface.upsert` | `blackboard_update` | kit (`blackboard`) | Collected workflow variables. |
| `translation` | `translation` | kit (`translations`) | Live translation joined onto its transcript turn (A4): original stays primary, translated line beneath, pending inferred. The only undotted kind — kept as-is (G14 nit (a) closed as accepted; renaming buys no function). |
| `operator.inquiry` | `operator_inquiry` | kit (`reactiveThread` + `operations`) | The operator's own reactive question, replayable since G15: `{inquiryId, question, operationId?}` projected as a `user` message in stream order. The client generates `inquiryId` on `ask()` and the BFF echoes it, so the optimistic message reconciles by exact id (G15-R1a). |
| `operation.update` | `operation_update` | kit (`operations`, derives `isGenerating`) | Reactive-operation lifecycle `{operationId, state: submitted\|waiting\|completed\|failed, errorMessage?}` into `state.operations` (G15-R1: per-operation, so overlapping operations hold the running state; failures keep `errorMessage`). The question travels on the inquiry, not here. |
| `workflow.update` | `workflow_state` | kit (`workflow`) | SOP step machine; capture via `requiredVariables` → `updateBlackboard`. |
| `gate.pending` | `gate_pending` | kit (`pendingGates`) | Confirmation gate with server-projected `parameterSummary`. |
| `tool.execution` | `tool_execution` | kit (`toolExecutions`) | Explicit tool telemetry feeding the derived Tool history view. |

## Normalization guarantees

The normalizer (arriving with the text slice) preserves the source
portal's hardening, which the models' bounds mirror:

- Every string is length-bounded; every list is capped (50 knowledge
  sources, 20 tool executions, 20 smart replies, 50 message parts).
- URIs must be https with a host or they are dropped.
- Floats are finite and range-clamped.
- Tool failures follow the A1 normative mapping (`ToolCallResult.error`,
  or a content envelope with `status: "error"` / non-empty
  `errorMessage`, → `FAILED`); the CES/A2A envelope is stable.
- When anything is clipped, `truncated` is set and a `companion_status`
  with `state: "truncated"` accompanies it — the UI says so instead of
  silently showing less.
- Unrecognized provider content becomes `companion_status` with
  `state: "unsupported"` and a stable code. The normalizer never invents
  fields, rewrites provider content, or maps unknown shapes onto known
  payloads.
- DLP: `resultPreview` is a bounded (2,000 chars) text-only projection;
  raw provider JSON, tool **arguments**, and full provider resource names
  never reach the browser; gate `parameterSummary` is server-projected.
- Live translation maps from `TranslationSuggestion`
  (`GeneratorSuggestion` field 6; `MessageEntry` role/text/language_code)
  per A4 — finalized utterances only on voice; glossaries change text,
  not shape.

## Derived surfaces

**Tool history** is not a pushed UI surface: the kit aggregates explicit
`tool.execution` telemetry (deduped by `executionId`, latest state wins),
and the console renders a selector over that state, deriving each row's
origin from whether the execution also rides a reactive answer.

## Appendix: console host extensions (`host.*`)

The G10 namespace carries what the kit does not model yet. The console
defines `host.delivery_failure` (`host_delivery_failure` payload with
`messageId`, `failureStatus`, `failureCode`) to record when a saved human
turn failed delivery to Agent Assist, so replay and live streams remain
honest about failed turns. `host.operation` retired on 2026-08-27 when
kit gap **G15** landed `operator_inquiry` and `operation_update` as
canonical payloads. The mechanism (namespaced `host.*`/`custom.*` kinds
passed through to the host) remains part of the contract for future ports.

## What the demo profile actually emits

The configured demo Companion (2026-08-27) produces: proactive guidance
from seven `CUSTOMER_MESSAGE`-triggered instructions with two read-only
CES tools; reactive answers with citations and tool executions; and a
`MANUAL_CALL` structured summary. Smart replies and sentiment are **not**
configured on the current profile; live translation requires a
live-translation generator on the conversation profile. Unconfigured
surfaces stay in the contract and render in the catalog from fixtures,
but a live run today will not emit them.

## Change rules

1. The payload union is the kit's to change; console needs route through
   the gap ledger (`middleware/client/docs/console-adoption-gap-analysis.md`).
   New payload types are additive, and both ends have exhaustiveness
   guards: the backend union's contract test, the fixture map
   (`satisfies Record<CorePayloadType, …>`), and the UI surface registry.
2. Host-extension payloads are the console's to change, in the appendix
   and `frontend/src/state/conversationState.ts` together.
3. Provider-schema uncertainty is settled against the live service, recorded
   in `.adlc/findings.md`, and reflected back into this document before code
   relies on it.
