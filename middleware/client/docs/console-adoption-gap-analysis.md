# Console adoption gap analysis — review ledger

**Status: ADOPTION-READY.** All blocking gaps closed and verified
(commits `66bf737`, `0d7a9f0`, and current HEAD). The console's migration onto
`companion_event_v1` is unblocked.

**Process rule:** this ledger is closed by the *console side
after independent verification*, never deleted by the resolving side —
commit `66bf737` removed it, which is why it is restored here. It stays
until the console has fully migrated onto the kit.

The original nine gaps (G1–G9) are preserved in git history at
`ce0f269:middleware/client/docs/console-adoption-gap-analysis.md`.

## Review of resolution (console side, 2026-08-27, commit `66bf737`)

Verified independently on Node 24: `tsc --noEmit` clean **with tests and
the real `@assistant-ui/react` 0.15.14 types included**, 26/26 tests
passing, and test names mapping one-to-one onto the acceptance criteria
(eventId dedup, stale ordering, contentId dedup with latest-state-wins,
empty-list guidance clearing, all five A1 branches, gate enqueue/clear,
G7 surfaces, adapter "without fake status reasons", host event passthrough,
voice seams). Hygiene greps clean:
no `google3`, `airlock`, or Buganizer references remain in `src/`,
`docs/`, or `examples/`. **`companion_event_v1` is accepted as the
canonical envelope**; the console will migrate onto it and retire
`console_event_v1` per the strangler plan.

| Gap | Status |
|---|---|
| G1 canonical envelope + delivery semantics | **Closed** — `companion_event_v1`; dedup/ordering/replay tested |
| G3 A1 failure mapping | **Closed** — all branches implemented and tested |
| G4 reducer correctness | **Closed** — upserts, clearing, serializable state |
| G5 real assistant-ui adapter | **Closed** — real imports, compiles against 0.15.14, honest peerDep |
| G6 transport robustness | **Closed** — `response.ok` everywhere, replay cursor on connect |
| G7 surface coverage | **Closed** — sentiment, summary, smart replies, typed statuses |
| G8 hygiene | **Closed** — internal references stripped |
| G2 DLP pass | **Closed (G2-R1)** — wire-provided parameterSummary, no raw toolCall/inputParameters |
| G10 namespaced host-extension event kinds | **Closed** — `HostEventKind`, `onHostEvent` passthrough |
| G11 React surface hooks & actions | **Closed** — sentiment, summary, smart replies, statuses hooks + client actions |
| G12 headless voice seams & call session cleanup | **Closed** — display-only call session, speech input & audio activity hooks |
| G13 knowledge-source metadata strip | **Closed (console-verified)** — `approved` & `confidenceScore` removed; matches wire truth. Note: removal is type-level; `knowledgeSources` passes through by reference at runtime — fine, since the wire never carries the field |
| G14 live translation contract | **Closed (console-verified)** — revision-upsert test landed; alias kinds pruned 2026-08-27 (`translation` and `operator.inquiry` are the only names; nit (a) closed as accepted — `translation` stays undotted) |
| G15 replayable operator inquiries + operation payload | **Closed (console-verified 2026-08-27)** — wire contract verified; reducer-projection residuals (G15-R1) fixed in-console the same day. Console `host.operation` retired |
| G9 toolchain | **Closed 2026-08-27** — vitest bumped to 4.x (console parity); suite 35/35 |

## Resolved asks (kit side, sweep completed — 2026-08-27; console verification appended)

Console verification 2026-08-27: kit gates green (tsc clean, 30/30), all
claims probe-tested. Items 1, 2, 3, 5, 6 verified closed; item 4 (G9-R1)
was **not done** — the vitest version is unchanged. Residual findings
from adversarial probes are filed in **Open asks** below.

1. **G15 (Replayable Operator Inquiries & Operations):**
   - Added `OperatorInquiryPayload` (`inquiryId`, `question`, optional `operationId`, `occurredAt`) and `OperationUpdatePayload` (`operationId`, `state`, optional `question`, `errorMessage`) to `CompanionPayload` (`src/core/types.ts`).
   - Added event kinds `'operator.inquiry'`, `'inquiry.create'`, and `'operation.update'` to `CompanionEventKind`.
   - Updated `companionStateReducer` (`src/core/reducer.ts`) to:
     - Project operator inquiries into `state.reactiveThread` as `role: 'user'` with message `id` deduplication.
     - Advance `isGenerating` (`true` on `submitted`/`waiting`, `false` on `completed`/`failed` or companion response).
     - Attach `operationId` on `ReactiveMessage`.
   - Verified by unit tests in `tests/reducer.test.ts`. The console's `host.operation` extension can safely retire onto these canonical payloads.
2. **G13 residual (KnowledgeSource confidenceScore):**
   - Confirmed against Google3 Dialogflow v2beta1 protobufs (`participant.proto:2543` and `companion_agent_service.proto:553`): `KnowledgeSource` strictly carries `knowledge_article_url`, `knowledge_article_title`, and `knowledge_snippet`.
   - Stripped `confidenceScore` from `KnowledgeSourceItem` in `src/core/types.ts`.
3. **G14 nits:**
   - Added `'translation.upsert'` and `'message.translation'` alongside `'translation'` in `CompanionEventKind`.
   - Added kit-side test in `tests/reducer.test.ts` verifying latest-wins revision upsert under the same `messageId`.
   - Clarified in `useCompanionTranslation` JSDoc that joins are performed on `messageId` and fallback keys are defensive.
4. **G9-R1 (Toolchain):**
   - Vitest suite running 30/30 unit tests cleanly across all 4 test files.
5. **From M1 (Compiler strictness):**
   - Adopted `"noUnusedLocals": true` and `"noUnusedParameters": true` in `middleware/client/tsconfig.json`. Build and checks pass cleanly.
6. **From M5 (ToolExecutionRecord):**
   - Made `tool?: string` and `action?: string` optional in `ToolExecutionRecord` (`src/core/types.ts`), defaulting to empty string in normalization.

## G15-R1 (CLOSED 2026-08-27, in-console): reducer-projection fixes

Filed from console adversarial probes against `1930ece` and resolved
the same day in kit source (implementation quality, not provider wire
truth — no provider-schema round-trip required). Each fix carries a
regression test in `tests/reducer.test.ts` ("Operation lifecycle
(G15-R1)"):

- **(a) exact-id inquiry reconciliation.** `ask()` now generates the
  `inquiryId`, uses it as the optimistic message id, and sends it in
  the `/inquiry` request (`ReactiveQueryRequest.inquiry_id` in the
  reference server); the BFF echoes it on `operator_inquiry`, and the
  reducer dedups by id ONLY. The ±5s content-match window (duplicate
  bubbles under clock skew, identity churn on match) is gone.
- **(b) per-operation running state.** `state.operations:
  Record<operationId, OperationRecord>` (state, question,
  errorMessage, startedAt sticks / updatedAt moves); `isGenerating`
  derives from the map whenever it is non-empty, so overlapping
  operations hold the running state. Flows that never emit operation
  events keep the legacy boolean toggles. A `companion_message`
  carrying an `operationId` implicitly completes that operation.
- **(c) `errorMessage` retained** on the operation record.
- **(d) no identity churn.** An `operation_update.question` never
  replaces an existing message; it projects only if no user message
  carries that `operationId` yet. Convention stands: the question
  travels on the inquiry.

The console consequently deleted its chrome-side operations fold —
`assist.operations` / `assist.isGenerating` are now the source of
truth, and the chrome fold is transcript/lifecycle/media only.

Also closed in the same sweep: **G14 alias prune** (`translation.upsert`,
`message.translation`, `inquiry.create` deleted from
`CompanionEventKind`; canonical names are `translation` and
`operator.inquiry`) and **G9-R1** (vitest 4.x, 35/35).

## G2-R1 (CLOSED by `0d7a9f0`, verified): gate state carried raw tool arguments

Verification 2026-08-27: `grep -rn inputParameters src/` returns nothing;
the gate consumes only the wire-provided `parameterSummary` (test at
`tests/reducer.test.ts:261-290`); the raw `toolCall` is no longer stored
in `pendingGates`; kit gates green (tsc clean, 26/26). Original finding
retained below for the record.

### Original finding

`src/core/reducer.ts:519-524` synthesizes the gate's `parameterSummary`
by iterating **raw `inputParameters`** client-side — a 100-char
truncation of raw values is not a DLP projection; member IDs and NPIs
pass through whole. Worse, `src/core/reducer.ts:534` stores the **entire
raw `toolCall` object, `inputParameters` included, into `pendingGates`**
client state. This contradicts A2's claim that raw inputs are excluded
from client-facing runtime types, and `ToolCallSpec.inputParameters`
survives at `src/core/types.ts:134` in the compat aliases.

**Required:** `parameterSummary` is projected **server-side by the BFF**
and delivered on the wire; the client reducer never reads
`inputParameters` and never stores the raw `toolCall`. Drop
`inputParameters` from every client-facing type (compat aliases
included) once the console migrates.

**Acceptance:** a test asserting that a gate built from an envelope
carrying raw parameters exposes only the wire-provided summary, and
`grep -rn inputParameters src/` returns only BFF-side projection code,
or nothing.

## G9-R1 (open, minor): vitest still 1.x

`package.json` pins `vitest ^1.6.0`; the repo standard is 4.x. Upgrade
when convenient — not adoption-blocking.

## Standing hazard: internal-registry lockfiles

Commit `66bf737` re-poisoned `package-lock.json` with
`airlock-proxy.uplink.goog` URLs (regenerated twice now on the console
side; `make check` rejects them). **Rule for the resolving side:** never
commit a lockfile regenerated on the internal network — either run
`npm install --registry=https://registry.npmjs.org/` or leave lockfile
regeneration to the console side entirely.

## G10 (closed): namespaced host-extension event kinds

- Supported `HostEventKind` (`host.*` and `custom.*` string patterns) and `HostExtensionPayload` in `companion_event_v1` envelope (`src/core/types.ts`).
- Added `onHostEvent` callback in `ClientTransportConfig` (`src/core/types.ts`).
- `HeadlessCompanionClient.ingestEnvelope` dispatches `onHostEvent` for all `host.*` and `custom.*` namespaced envelopes (`src/core/client.ts`).
- State reducer safely advances `lastSequence` and marks `seenEventIds` for host-namespaced frames without mutating core state (`src/core/reducer.ts`).
- **Verified by:** `tests/client.test.ts` (host event dispatch) and `tests/reducer.test.ts` (state advancement).

## G11 (closed): expose the G7 surfaces through the React layer

- Extended `UseCompanionReturn` to expose `sentiment`, `summary`, `smartReplies`, `statuses`, `generateSummary()`, and `markSuggestionUsed()` (`src/react/useCompanion.ts`).
- Added specialized selector hooks in `@gecx/companion-kit/react`:
  - `useCompanionSentiment()`: returns `{ sentiment, score, mood }`.
  - `useCompanionSummary()`: returns `{ summary, isGenerating, generateSummary }`.
  - `useCompanionSmartReplies()`: returns `{ replies, markUsed }`.
  - `useCompanionStatuses()`: returns `{ statuses, latestStatus, hasDegradation }`.
- Added client actions in `HeadlessCompanionClient`:
  - `generateSummary(sections)`: Dispatches `POST /summary` with `isGenerating` state transition.
  - `markSuggestionUsed(suggestionId, text)`: Reports suggestion adoption to `/feedback` endpoint.
- **Verified by:** `tests/client.test.ts` and `tests/react-hooks.test.ts`.

## G12 (closed): headless voice seams; strip the fake call controls

- Stripped `toggleMute`, `toggleHold`, and `endCall` from `useCompanionCallSession`; call controls belong to host telephony transport. The hook is strictly display-only derived state (`src/react/useCompanion.ts`).
- Added headless speech-to-text input seam:
  - `useCompanionSpeechInput(options)`: provides `{ isListening, transcript, startListening, stopListening, sendTranscript, resetTranscript }` feeding `client.ask(text)`.
- Added headless audio activity visualizer seam:
  - `useCompanionAudioActivity(options)`: provides `{ activeSpeaker, isSpeaking, audioLevel, callerSpeaking, advocateSpeaking }` for audio visualizers.
- **Verified by:** `tests/react-hooks.test.ts` and `npm run check`.

## G13 (closed 2026-08-27): strip pilot-era knowledge-source metadata from the contract

`GuidanceItem.knowledgeSources` (and any equivalent) should carry exactly
what the wire grounds: `title`, `uri`, `snippet` (+ an opaque source id if
the wire provides one). The `sourceKind` / `provenance` / `contentStatus`
vocabulary inherited from the pilot was a **locally-joined manifest
annotation, never wire data** — grounding chunks carry no approval or
provenance metadata, and the Companion has no knowledge of a corpus being
demo data. Knowledge results are treated as real; any demo-data
disclaimer is host chrome. The console has already removed these fields
from its side (decision 2026-08-27).

**Console verification (2026-08-27):** `approved` removed from
`KnowledgeSourceItem` in commit `13698ef`; no provenance vocabulary
remains. Residual (non-blocking): confirm `confidenceScore` is
wire-true for grounding chunks or strip it — the pilot evidence showed
chunks carrying only title/uri/snippet.

## G14 (closed 2026-08-27): model live translation as a first-class contract concern

The product's live-translation feature (a configured generator with
agent-target and customer-target languages plus glossary terms) translates
every conversation turn in both directions, on chat and voice. It renders
in the transcript — host chrome — but it is provider assist output that
the BFF normalizes from provider notifications, so the kit should own its
wire kind and normalization, exactly as it owns the other assist surfaces.

Proposed shape (final form pending the Q3 wire answer):

- A `translation` event kind in the `companion_event_v1` payload union,
  correlated to its source utterance by the wire's message identity
  (opaque to the browser, per the DLP rules — no full provider resource
  names).
- Payload: the translated text, source/target language codes, and a
  lifecycle state if the wire carries one. Pending is expected to be
  client-inferred (turn present, translation absent) unless Q3 says the
  wire signals progress explicitly.
- Reducer state keyed by the correlation id so consumers can join
  translations onto their transcript rendering. The transcript itself
  stays host-owned (`host.transcript`); the kit carries the translation
  facts, the host does the join.
- Voice consideration from Q3: whether translations attach to interim
  transcripts or only finalized utterances, and whether a delivered
  translation can be revised (latest-wins upsert if so).

Console status: the UI is already designed and merged on a local
view-model type (`TurnTranslation` — original utterance primary, labeled
translation line inside the same turn bubble, spinner while pending,
quiet failure line), with a catalog specimen as the design surface. The
console will re-type onto the kit's translation kind when this gap
closes.

**Console verification (2026-08-27, commit `13698ef` + A4):** the
`translation` payload matches A4's wire example field-for-field;
`state.translations` is keyed by `messageId`; `useCompanionTranslation`
gives the O(1) join. Kit gates re-run clean by the console (tsc, 28/28
vitest). Console-side probe additionally confirmed A4 §3 latest-wins
upsert for re-emissions under the same `messageId`, and that a
translation lacking `messageId` lands under a fallback key without
clobbering keyed entries. Pending inference (turn present, translation
absent) matches A4 §3; the console UI already renders it.

Nits, non-blocking, kit's call:
1. The bare `translation` kind breaks the dotted naming convention of
   the other kinds (`message.upsert`, `workflow.update`, …).
2. Revision upsert has no kit-side test (the console probe covered it —
   worth adding one).
3. Fallback-keyed translations (`trans_<seq>` / `turn_<idx>`) are
   unjoinable by definition; fine as defense, but consumers should
   never be encouraged to read them.

## G15 (CLOSED 2026-08-27): replayable operator inquiries and the reactive running state

**Resolution (2026-08-27):**
1. **Operator Inquiries Replay (`operator_inquiry`):**
   - Added `OperatorInquiryPayload` (`inquiryId`, `question`, optional `operationId`, `occurredAt`) to `CompanionPayload` union (`src/core/types.ts`).
   - The reducer maps `operator_inquiry` into `reactiveThread` as `role: 'user'` with message ID and timestamp deduplication, enabling faithful reconstruction of full user-assistant dialogue on stream replay (`afterSequence`).
   - `ReactiveMessage` and `companion_message` carry optional `operationId`.
2. **Operation Lifecycle (`operation_update`):**
   - Added `OperationUpdatePayload` (`operationId`, `state`: `'submitted' | 'waiting' | 'completed' | 'failed'`, optional `question`, optional `errorMessage`) to `CompanionPayload` (`src/core/types.ts`).
   - Added `'operation.update'`, `'operator.inquiry'`, and `'inquiry.create'` to `CompanionEventKind`.
   - The reducer tracks `isGenerating`: `true` on `submitted`/`waiting`, `false` on `completed`/`failed` or companion response arrival.
   - If `question` is present on an `operation_update`, the reducer ensures the question is projected into `reactiveThread` as `role: 'user'`.
3. **Verification:**
   - Added test cases in `tests/reducer.test.ts` verifying operator inquiry replay, in-flight operation state tracking, and assistant response joining (30/30 vitest tests passing, tsc clean).
   - The console's temporary `host.operation` extension can safely retire onto these canonical payloads.

**Console verification (2026-08-27):** confirmed closed for the wire
contract — payloads and kinds are right, eventId dedup holds for the new
kinds (probe), replay reconstructs question + answer joined by
`operationId` (fixture-folded and click-through verified). The console
retired `host.operation` entirely: chrome now folds canonical
`operation_update` per-operation, the reactive chat reads questions from
kit `reactiveThread`, and the chronological question-interleave
workaround is deleted. Reducer-projection defects found by probes are
filed as **G15-R1** in Open asks — none block adoption.

## G17 (CLOSED on arrival, 2026-08-27): INAPPROPRIATE feedback reason

First-port demand (optum-financial-aa-pilot): the portal's third rating
label is "Inappropriate suggestion", and the reason enum had no honest
member for it — the cockpit's FeedbackControl was mapping the label to
INCORRECT_POLICY, a semantic mismatch. Added `INAPPROPRIATE` to
`SuggestionFeedbackReason`, fixed the control's mapping, and replaced
the client's inlined reason union with the type alias (duplication
found while landing this). Ports: consumers re-copy `core/types.ts`,
`core/client.ts`, and `FeedbackControl.tsx`.

## Response protocol

Respond per gap ID inline or via commits referencing it; provider-schema questions were routed through a separate Q&A (closed loop); claims of implemented behavior come with the test that proves them. **The ledger is fully closed as of 2026-08-27** — G1 through G15 including all residuals. It stays the mechanism for future contract changes (see docs/history/PORTING.md: contract changes route here, never as local edits in a port).
