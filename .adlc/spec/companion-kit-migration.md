# Companion-kit migration

## Summary

The kit is adoption-ready (`companion-kit/docs/console-adoption-gap-analysis.md`
— all blocking gaps closed and console-verified). This spec sequences the
console's migration onto `companion_event_v1` as the kit's first customer,
and the retirement of `console_event_v1`. Card shapes are accepted as of
2026-08-27 ("shape of the components is now acceptable"); this migration
changes types and data flow, not appearance.

Standing seams (do not relitigate): the kit owns the BFF wire contract and
core client runtime; this repo owns the UI (cockpit, cards, catalog) and
the host chrome (transcript, controls, composers). The console consumes the
kit exactly as a customer would — through its exported primitives only.

## Slices

### October 19, 2026 consumer cleanup

GECX Demo Console now owns the Kit. This console consumes Kit 0.3.0 from
committed source `4b127ccc50612f49b15f53e5092bcec6c3cd4473`, recorded in
`companion-kit.toml`. The React Ask thread uses the shared state-fed
`assistant-ui/state` binding while retaining the console's message conversion,
host-operation state, and provenance. The standalone Replay projection includes
that pure binding without the live client or its transports.

The prototype Ask microphone and `useCompanionSpeechInput` are removed. They
never supplied platform speech input. Conversation audio, telephone/browser
microphone ownership, Replay, Cue, the interactive design catalog, and tool
approvals remain supported. Typed Ask replaces the microphone-toggle catalog
check. The M4 microphone and local-binding notes below describe the August
implementation and are superseded by this cleanup.

Accepted locally on implementation `78e1c1e`: `make check J=2` and
locked-install `make ci J=2` pass all six lanes (1,206 gateway, 178 Replay,
268 Kit, 539 frontend, 41 distribution cases), lint/types/knip, exact-source
provenance, and production build. The 45 DTO/recording compatibility cases
remain outside the managed Kit export.

Exporter follow-up `d296426` preserves older pins' original export sets;
the repository/distribution check and locked-install CI pass all 42 cases, including the older
layout and missing-source preflight. Actual archive `0a84786` also projects
with its original two exports and no new binding files. This does not change
the current Kit pin or application behavior.

Verified: `npm --prefix frontend run build:replay` passes its live-source
boundary gate, the materialized slim React host typechecks with only that
projection, and `uv run verify/replay_uim.py` passes the actual production UIM
Replay host (transcript, guidance, tool cards, private Ask, rewind, restart).
Local Playwright catalog checks pass typed Ask and its answer, approval
confirmation, microphone absence, and stock/GECX light/dark themes without
page errors; screenshots were inspected. The compact gallery probe initially
expected decided cards to disappear, then was corrected to the existing
confirmed/disabled presentation contract.

The source owner's ignored
`.artifacts/companion-kit-assessment-20261019/cleanup-aa-*` logs and
`cleanup-catalog-browser*` records hold the results; AA's native Replay images
remain in `verify/results/replay_uim/`. These are controlled local responses,
not new live provider, business-tool, audio-media, or hosted qualification.
The retained provider/resume helper still has no console integration. No
parameter editor, history policy, or mock-transport redesign was selected.
Commits remained local at the October 19 acceptance. On October 20, Bobby
authorized pushing `feat/companion-kit-consumer` and GECX's corresponding
`feat/companion-kit-handoff` for review and a merge decision from another
machine. Both are published to their `origin` remotes; the related
`loso-builds` branch is `docs/companion-kit-ownership`. No merge or deployment
was selected. The source pin and validation results are unchanged.

### M1 — Dependency and resolution

Add `@gecx/companion-kit` as a real dependency of `frontend/`
(first-customer honesty: it appears in package.json). Monorepo-phase
resolution maps the package name to `../companion-kit/src` in vite,
vitest, and tsconfig paths so no dist build-order coupling exists; the
kit's own gates keep running in its directory. Note: a naive
`npm install ../companion-kit` failed on first attempt — resolve the
install mechanics here (file: protocol dependency plus aliases is the
intended shape; npm workspaces are the fallback if file: fights us).

**Acceptance:** frontend imports a kit type and a kit function in a smoke
test; `make ci` green with no kit dist present.

**Done (2026-08-27).** The recorded install failure was pilot error:
the command ran from the repo root, where `../companion-kit` does not
exist — from `frontend/` the file: install works first try. Landed:
file: dependency, source aliases in vite/vitest/tsconfig,
`react`/`react-dom` type-identity paths plus `resolve.dedupe` (the
kit's nested node_modules would otherwise double React), four dead
identifiers cleaned out of kit src (its stricter-flag debut), and the
smoke test folds a translation envelope through the kit reducer.

### M2 — Cards re-type onto the kit

| Console piece | Migrates to |
|---|---|
| `GateCardData` (local) | kit `ConfirmationGate` (wire-provided `parameterSummary`) |
| `WorkflowCardData` (local) | kit `WorkflowState` / step types (incl. capture via `updateBlackboard`) |
| Guidance/status/summary/smart-reply/sentiment card props | kit state types (`GuidanceItem` etc.) |
| `FeedbackControl` vocabulary | kit enums: rating `HELPFUL/UNHELPFUL/CLICKED_AND_COPIED/DISMISSED`, `reasonCode` from the kit's reason enum, note → `editedText`. UI labels stay friendly; the mapping lives in the control. |
| Tool history entry type | kit `ToolExecutionRecord` (A1 states) |

Delete the local kit-shaped types. Cards keep their exact rendered
appearance — the catalog is the regression surface.

**Acceptance:** `grep` finds no local duplicates of kit shapes; catalog
renders identically (manual pass, all four themes).

**Done (2026-08-27).** All cards take kit types natively
(`GuidanceItem`, `WorkflowState`, `ConfirmationGate`,
`ToolExecutionRecord`, `SentimentPayload`, `SummarySectionPayload`,
`CompanionStatusPayload`, `ReactiveMessagePartCitation`, feedback
enums); `GateCardData`/`WorkflowCardData`/`SuggestionRating` deleted;
gallery specimens re-authored natively in kit shapes; four-theme visual
pass clean. One bridge remains by design: `state/kitAdapters.ts`
converts the console_event_v1 fold output at the view boundary and is
deleted by M3. Two recorded data-level deltas: the workflow capture
placeholder derives from the kit's `requiredVariables` key, and
in-flight tool rows no longer carry a console-invented `displayDetails`
line (needs-confirmation rows keep theirs via the kit's
`confirmationPrompt` — the wire never had display text for running
tools).

### M3 — Fixtures and state onto `companion_event_v1`

- Re-author `frontend/src/fixtures/` as **`companion_event_v1` envelope
  streams**: kit kinds for assist surfaces plus namespaced host kinds
  (`host.transcript`, `host.lifecycle`, `host.media` — the G10 design)
  for chrome events, one stream, one sequence.
- Assist state folds through the **kit reducer**
  (`companionStateReducer`); chrome events fold through a new small
  `ChromeView` fold (transcript, lifecycle, media) fed by the G10
  `onHostEvent` path.
- `ConversationView` splits accordingly; `conversationState.ts` shrinks
  to the chrome fold. Tool history reads from kit state (it already
  derives this — do not duplicate).

**Acceptance:** catalog scenarios render as before from the new
fixtures; fold tests move to the chrome fold + kit-state selectors;
the payload-exhaustiveness guard is re-established against the kit's
payload union plus host kinds.

**Done (2026-08-27).** One stream, two folds: `foldAssist` runs the kit
reducer verbatim; `foldChrome` covers what the kit deliberately leaves
to the host (transcript, lifecycle, media, host extensions).
`kitAdapters.ts` is deleted. Design deltas from the plan, each
recorded: the kit's union carries transcript/lifecycle/media payloads
natively (its reducer no-ops them for the host), so chrome folds the
same payload types rather than `host.*` renames; the sole host kind is
`host.operation` (reactive running state + operator question — the
G15 workaround); the pushed `citation` surface has no kit equivalent
and is retired (citations render in-thread and as knowledge sources);
tool history is a selector over kit `toolExecutions` with origin
derived from reactive-answer membership, fed by explicit
`tool.execution` telemetry events. The transcript translation join is
live (`state.translations` → message metadata → `MessageTail`), with
new `liveTranslation` and `workflowAndGates` scenarios; gates and the
workflow now render in the proactive feed from kit state. The
exhaustiveness guard is `satisfies Record<CorePayloadType, …>` over
the kit union plus a host-payload record.

### M4 — Runtimes onto the kit

- Reactive chat: consume the kit's assistant-ui adapter (it compiles
  against 0.15.14) or a thin hook over kit state if the adapter's
  message mapping falls short — evaluate against our proven
  `useCompanionChatRuntime` and keep whichever is smaller.
- Transcript: stays host-owned (external-store runtime over
  `ChromeView`), keeps the `gecx-human-thread` marker and per-speaker
  composer policy.
- Wire card actions to the kit client where live: `submitFeedback`,
  `markSuggestionUsed`, `confirmGate`, `updateBlackboard`,
  `useCompanionSpeechInput` behind the composer mic.

**Acceptance:** catalog interactions (feedback states, gate buttons,
capture submit, mic toggle) drive kit client calls in a mock-transport
test.

**Done (2026-08-27).** Every catalog scenario now runs a real
`HeadlessCompanionClient` (mock transport) that replays the fixture
envelopes — state from the client, actions to the client — and
`CockpitGrid` wraps its panels in the kit's `CompanionProvider`, so the
cockpit consumes the kit exactly as a customer would. Wired:
`submitFeedback` (thumbs → HELPFUL/UNHELPFUL + reasonCode; note →
editedText on the UNHELPFUL path), `markSuggestionUsed` (guidance
replies and smart replies, by suggestion id), `confirmGate`,
`updateBlackboard` (workflow capture), `ask`/`generateSummary`, and the
composer mic on the headless `useCompanionSpeechInput` seam (real STT
arrives with the voice slice). Adapter decision recorded: the console
keeps its thin external-store hook for the reactive thread instead of
the kit's assistant-ui adapter — it is smaller and merges the
`host.operation` chrome (running state + operator question) that the
kit cannot carry until G15 closes. Acceptance test:
`hosts/catalog/scenarioActions.test.tsx` (mock-transport client calls
for gate/feedback/capture, mic seam toggle).

### M5 — Backend flips to the kit contract; `console_event_v1` retires

- The FastAPI backend becomes the reference server for
  `companion_event_v1`: SSE stream with `afterSequence` replay, the A1
  tool-failure mapping, and the DLP projection (bounded `resultPreview`,
  server-projected gate `parameterSummary`, no tool arguments, opaque
  IDs) in the normalizer it gains in the text slice.
- Backend models regenerate the browser schema in kit vocabulary; the
  console's OpenAPI→TS pipeline continues from the backend as the
  source of route types, while event payload types come from the kit.
- Delete `console_event_v1` models and their tests; rewrite
  `docs/reference/event-contract.md` to declare the kit's contract canonical with
  a host-kinds appendix (transcript/lifecycle/media payload shapes —
  these become the console's contribution, specified, not implicit).

**Acceptance:** one contract in the tree; repo greps find no
`console_event_v1`; `make ci` green.

**Done (2026-08-27).** `backend/src/console/events/models.py` now
mirrors the kit's payload union field-for-field (plus the
`host_operation` extension payload and a kind pattern admitting
`host.*`/`custom.*`), with the DLP bounds preserved as Pydantic
constraints and the A4 translation payload included. Contract tests
rewritten against the kit vocabulary (29 backend tests, including a
compile-time-style union-coverage check and host-kind acceptance).
`frontend/src/api/contract.ts` shrank to route types only — payload
types come from the kit. `docs/reference/event-contract.md` rewritten: the kit's
contract declared canonical, a consumption map (which fold owns each
payload type), the A1/A4 normalization guarantees, and the host-kinds
appendix specifying `host.operation` with its G15 retirement path. The
only remaining `console_event_v1` text in the tree is the historical
note in the models docstring. The live SSE stream + normalizer land
with M6 (text slice) on these models.

**Post-migration (2026-08-27):** kit gap G15 closed (`operator_inquiry`
/ `operation_update` canonical payloads, verified `1930ece`), and the
console retired `host.operation` end to end (`3c19e32`) — the console
defines no host extensions. Later the same day the G15-R1 residuals
were fixed in kit source (per-operation `state.operations` with derived
`isGenerating`, exact-id inquiry reconciliation, alias kinds pruned,
vitest 4.x), letting the console delete its chrome-side operations fold
too: the chrome fold is transcript/lifecycle/media only, and the gap
ledger is fully closed.

### M6 — Live text slice (pre-existing plan, now on kit rails)

The single-operator controller + provider calls (analyzeContent,
suggestions:generate, Pub/Sub ingress) land behind the kit contract —
the original text vertical slice, unchanged in product scope
(`text-conversation-runtime.md`), now emitting `companion_event_v1`.
Live acceptance still gated on the demo profile selection (RUN.md
blocker) and a ping before the first billable conversation.

## Open inputs that do not block M1–M4

- Q2 — **answered (A5)**: no web-search surface needed; grounded
  citations arrive through the existing knowledge/citation fields and
  rendering `CitationSources` fulfills all display obligations. No
  console or kit change required.
- G13 — **closed**: `approved` stripped from the kit's
  `KnowledgeSourceItem`. Residual with the kit: confirm
  `confidenceScore` is wire-true or strip it.
- Live translation — **contract landed (A4 / G14 closed)**: the kit
  ships a `translation` kind, `state.translations` keyed by
  `messageId` (latest-wins on re-emission), and
  `useCompanionTranslation(messageId)`. The console UI
  (`TurnTranslation` on the `MessageTail` slot) is merged; M3's chrome
  fold joins `state.translations` onto `host.transcript` turns via
  message metadata (pending = turn present, translation absent, per
  A4 §3), and M5's normalizer maps `TranslationSuggestion`
  (GeneratorSuggestion field 6; MessageEntry role/text/language_code)
  per A4 §1–2. Fixtures for a bilingual scenario land in M3.
- Text-size validation happens at the gecx design pass: card type moves
  onto the design-system ramp with the ratified 11px floor; the catalog
  at true rail width is the test bench.
- Parked gecx-pass items: sliding pill thumb (motion), optional code-y
  mono face for tool names, dark-mode flash review.
