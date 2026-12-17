# 01 · Assist panel fidelity

Covers **REQ-C5** (dedupe tool calls), **REQ-B6** (guidance accumulates),
**REQ-C6** (confirm gate executes), **REQ-D4** (raw payload to the module —
decision), and the theming pass. Everything here is visible in a demo on both
views.

## C5 — one tool call, one row

**Today.** Google attaches the same tool call to every guidance card it
produced it for: identical `answerRecord` and `createTime`, different card.
The normalizer emits one `tool.execution` per attachment
(`provider_events/normalizer.py`, the `embedded_tools` → `latest_tools` loop
keyed by `execution_id`), and the kit reducer upserts by `executionId`
(`middleware/client/src/core/reducer.ts:219 upsertToolExecution`). Live: two
identical rows on one card, five in Tool history for a 4-turn call (UIM-10,
UIM-55).

**Change.** Dedupe at the source. In the normalizer, the identity of a tool
execution is its provider `answerRecord` when present (fall back to the
existing `execution_id` derivation when absent). Attachments that share an
`answerRecord` collapse to one `ToolExecutionRecord`; a later attachment with
a newer `state` (e.g. `NEEDS_CONFIRMATION` → `COMPLETED`) updates it. The
reducer needs no change if the record's `executionId` is stable across
attachments — confirm with a test that two attachments of one call produce one
`toolExecutions` entry.

**Tests.** Normalizer: a push message with one call attached to three
guidances yields one `tool.execution`; two messages with the same
`answerRecord` and different states yield one record in the newest state.
Kit: `upsertToolExecution` given the same `executionId` twice → one row.

**Status 2026-09-05.** Verified (requirements C5), on a fresh load as well as
incrementally. Four module facts changed the design on the way, all probed
live against the shipped module: Tool history reads only the last guidance
of a response (UIM-69); the first push after "ready" lands before the module
listens (UIM-70); Tool history keys its rows by the tool call's
`answerRecord` and lists a call only when it carries a `toolCallResult`
(UIM-73); and the provider re-attaches a tool call to every later card
frozen at its original state (UIM-74). Each tool call now carries its own
record derived from the execution id, finished executions always carry a
result, and card copies resolve through the kit's latest state before the
dedupe memo sees them.

**Verified when.** A live 4-turn call shows one `get_member_context` row per
distinct call in Tool history on both views.

## B6 — guidance accumulates; an empty turn clears nothing

**Today.** `middleware/client/src/core/reducer.ts:579-582`: an explicit
`guidances: []` clears the panel. REQ-B5 makes empty turns routine (most turns
past six return nothing), so a card can vanish mid-call. Check who sends
`[]`: the normalizer's `companion.surface.upsert` payloads, the UIM adapter
(`middleware/client/src/uim/analyze-content-adapter.ts`), or the reducer's own
reactive path.

**Change.** An empty `guidances` list is a no-op for accumulated guidance.
The only things that remove a card: the agent dismissing it, the call ending,
or a card with the same `contentId` replacing it. Keep the reducer's
`contentId` upsert. If the director/fixture path relies on `[]` to reset
between scenes, give it an explicit `reset` action instead of overloading an
empty list.

**Tests.** Reducer: two guidance cards, then a payload with `guidances: []` →
both remain; then a payload re-sending card A → still two, A updated.
Fixture catalog: the director's scene reset still clears.

**Verified when.** A live call past turn six keeps every earlier card.

**Status 2026-09-05.** Verified — seven turns, two of them empty, six cards
kept (requirements B6).

## C6 — confirming a `NEEDS_CONFIRMATION` card executes the tool

**Today.** `POST /api/v1/kit/gate` → `501 GATE_CONFIRMATION_UNSUPPORTED`
(`kit/service.py` `gate`). The card renders; the button does nothing.
Proven live (UIM-45, `docs/research/reactive-companion/e12_confirm_gate.py`): posting
to the HUMAN_AGENT participant's `analyzeContent` with
`suggestionInput: {action: "CONFIRM", answerRecord, parameters}` returns
`200 {}` and the tool executes; its result arrives on the Pub/Sub feed like
any other, so the existing pull → normalizer → SSE path renders the outcome.

**Change.**
- The BFF keeps the `answerRecord` for every tool execution it has seen,
  server-side, keyed by the `execution_id` it exposes to the browser
  (`event-contract.md`: provider resource names never reach the browser).
  Store it where the call's other provider correlation already lives
  (`provider_events/application.py` / the event repository), scoped to the
  call.
- `KitGateRequest` already carries `tool_call_id`, `action`
  (`CONFIRM`/`REJECT`) and `overrides`. `KitService.gate` resolves
  `tool_call_id` → `answerRecord` for the authorized call; unknown → 404
  `GATE_UNKNOWN_TOOL_CALL`; then calls a new
  `DialogflowClient.submit_suggestion_input(conversation, participant,
  action, answer_record, parameters)` on the HUMAN_AGENT participant.
  `overrides`, when present, become `parameters` (validated as a flat
  string→string map, bounded like workflow variables). `REJECT` maps to
  the provider's reject action if one exists in the same `suggestionInput`
  enum; if the live API rejects it, record that in the QA log and return
  `501` for `REJECT` only, with the reason.
- Response: `KitOperationResponse{state: "submitted"}`; the outcome is the
  `tool.execution` update that arrives on the feed. Optimistically mark the
  execution `RUNNING` in the call's event log so the button disables at once.
- Idempotent per `(call, tool_call_id, action)`.

**Tests.** Service: gate with a known call → provider client called with
the stored `answerRecord` and the right participant; unknown id → 404; a
second identical gate replays without a second provider call. Client:
request body shape matches `e12_confirm_gate.py` exactly. Routes: the 501
path is gone.

**Verified when.** Live: caller asks for a replacement card at wrap-up →
`order_new_card` renders `NEEDS_CONFIRMATION` → agent clicks confirm → the
row flips to completed with the preview result, on both views. The tool's
BFF endpoint (`/api/v1/companion-tools/order-new-card`) logs a `200`.

**Status 2026-09-05.** Verified end to end. UIM-71 lists the three gaps the
first live click exposed and their fixes. The provider publishes no
`COMPLETED` tool call after a proactive-path CONFIRM (UIM-72), so the gateway
closes its own loop: `begin_gate` indexes the RUNNING placeholder by
`(call, tool action)` and the companion-tool route that serves that call
appends `tool.execution` `COMPLETED` under the same `execution_id` with a
text-only preview (`kit/gate_completion.py`). Live: Approve → gate `200` →
CES called `order-new-card` → row `RUNNING` → `COMPLETED` with the preview,
gate card cleared, View 1 Tool history "order_new_card completed", View 2
Tool history one `order_new_card` row after a cold reload. View 2 has no
confirm control of its own (UIM-68); confirm is a View 1 action.

## D4 — raw payload to the module: decide, don't assume

**Conflict on record.** `live-portal-spec.md` §"Design decision: the widget
consumes raw, not normalized" wants the untouched provider payload on the
agent seat; `event-contract.md` forbids raw provider JSON in the browser.
Meanwhile the module rendered every live card correctly today from the
normalized state via the adapter (REQ-G3 Verified, UIM-64/65).

**Change.** Resolve by measurement, not by re-architecture: with the
normalizer's fall-through log clean, diff the fields the module's card and
tool renderers read (`middleware/client/src/uim/analyze-content-adapter.ts`
`toAnalyzeContentResponse`) against the normalized `ToolExecutionRecord` and
guidance payloads for one live call. If `inputParameters` and
`toolDisplayDetails` (or anything else the module reads) are missing or
lossy, add those fields to the normalized records — bounded and
value-scrubbed like their neighbours — so the adapter can pass them. Do not
add a raw pass-through. Record the outcome: D4 becomes **Corrected** ("not
needed, adapter is lossless for what the module renders") or **Verified**
("fields X, Y added").

**Tests.** Adapter: a normalized tool execution with `inputParameters` and
`toolDisplayDetails` round-trips to the module shape with both intact.

## Theming pass

**Today.** View 2 shows the module in its own material look inside our
shadcn-neutral chrome (`frontend/src/styles/tokens.css`, branding only via
the vendored `gecx-theme.css`). View 2 is forced light.

**Change.** Small, token-level: align `--radius`, surface/border, and the
primary blue used by the cockpit chrome with the module's, so the two panels
read as one console; keep the module in light and force the surrounding
cockpit to light on `join-uim.html` only (do not touch the native view's
dark mode). Verify in the fixture catalog host (`frontend/src/hosts/catalog`)
side by side, then live. No new tokens without a catalog screen showing them.

**Tests.** Catalog renders both views' shells; a snapshot of the token
values used by both panels' chrome matches.
