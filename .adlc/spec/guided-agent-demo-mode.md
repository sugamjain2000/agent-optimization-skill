# Guided Agent demo mode

## Summary

Add an agent-side Demo mode that walks a visitor through example Companion
events with **Back** and **Advance demo**. Each step presents one meaningful
build of a card or message, highlights that content, and shows progress.
Visitors can see pending, updated, and completed states in the intended order.

Live assistance remains the default. The existing Companion Kit contract and
cockpit render both sources. The frontend walkthrough is implemented locally at
`/guided.html?mode=demo` and in the catalog. The default `/guided.html` shows
Live as unavailable until explicitly switched to Demo. Connected session
integration remains deferred; backend extraction is paused during Optum testing.

## Scope

### Configurable packs and source ownership

Consolidate guided playback, the unrestricted director, demo presentation
helpers, authored fixtures, and their tests under `frontend/src/demo-mode/`.
Shared cockpit components and canonical Kit types stay in their current homes;
existing HTML URLs remain unchanged. Preserve the approved compact toolbar,
blue highlights without repeated labels, and visible disabled composers.

`demo-mode/pack.ts` is the versioned TypeScript authoring contract. A pack
contains `schemaVersion`, stable `id`, content `version`, deterministic
`clockStart`, customer context, introductory copy, and ordered `steps`.
Each step contains an ID, title, description, presentation target, and typed
canonical `CompanionPayload` deltas. The compiler supplies envelope metadata,
validates metadata/ordering/targets through the Kit, and produces the existing
replay model. No provider event schema or alternate card renderer is added.

`demo-mode/selectedPack.ts` imports exactly one checked-in pack for the build.
The initial pack retains the approved delayed-delivery story. Packs are
trusted source modules checked by TypeScript and tests, not uploaded JSON or
URL-selected content. Unknown schema versions, invalid metadata, duplicate
step IDs, empty builds, and unresolved targets fail validation. A fixture
pack can never configure live transport, a provider resource, branding, or
secrets. Live Companion YAML adoption remains separate backlog work.

`demo-mode/README.md` owns authoring, versioning, build selection, and the
leave-behind preparation checklist. Test a second synthetic pack to prove
customer context and step counts are not hard-coded. Run the existing frontend
gates, production build, and local browser rehearsal after the move.

### In

- An agent-side Live/Demo switch, explicit demo labeling, two navigation
  buttons, and a step title/count. Desktop only.
- One neutral, authored walkthrough using the current card and message types.
- Ordered multi-step builds, deterministic backward navigation, and a current
  content highlight that follows the walkthrough into the appropriate panel.
- Isolated mock Kit state and actions. Demo events never enter live history.
- Preserve the standalone director and catalog for unrestricted feature tests.

### Out

- A new card renderer, event vocabulary, BFF endpoint, or scenario editor.
- Autoplay, random event buttons, branching stories, and arbitrary step jumps
  in the customer-facing guided mode.
- Live audio simulation, a simulated peer joining the room, or fake provider
  availability. Example transcript content must be visibly synthetic.
- Porting the BFF, configuring the real Companion, or importing customer data.
  The [versioned Companion YAML entry](../roadmap/versioned-companion-agent-yaml.md)
  owns that separate configuration follow-up.

## Experience

The agent selects Demo while no real call is offering, connecting, active, or
reconnecting. The mode starts at the first checkpoint. A compact control strip
shows **Demo mode**, **Step 1 of N**, the checkpoint title, **Back**, and
**Advance demo**. Keep these controls visible while the assistance panels scroll.

Advance moves one checkpoint, including intermediate builds of the same card.
Back returns to the preceding checkpoint. Back is disabled at the first step;
Advance is disabled at the final step, which says **Demo complete** and offers
a secondary **Restart demo** action. Restart restores the first checkpoint.
The progress display is informational, not a way to skip steps.

Each checkpoint identifies the card, message, or region to inspect. Apply a
GECX-token blue highlight without repeated label copy. The compact single-line
toolbar names the step; use `aria-current="step"` and a polite
announcement of the step title/count without stealing keyboard
focus from navigation. Scroll the target into its own panel's visible area.
Reactive, tool-history, and summary steps select their respective tabs. Remove
the preceding highlight, while keeping the cockpit's normal content history.
Respect reduced motion and the existing proactive/reactive split.

Keep the existing Caller, Agent, and Companion composers visible but disabled.
Read-only composers dock outside the message scroll area. Guided reactive
checkpoints give the existing resizable chat panel more space so the question
and answer stay together. Ordinary cockpit defaults remain unchanged.

Card inspection, expansion, and existing citation reading remain available.
Guided mode disables free-form questions, summary generation, approvals,
variable submissions, feedback, and other actions that would change the
scripted state. Advance supplies the corresponding example outcomes. Any
read-only/disabled presentation props must preserve today's defaults outside
guided mode. The unrestricted director remains the place to exercise actions.

The first walkthrough covers:

| Area | Required builds | Highlight target |
|---|---|---|
| Context | Clearly synthetic conversation context | Transcript region |
| Proactive guidance | Initial guidance, then evidence/knowledge added to the same guidance identity | Guidance card |
| Workflow | Started, partially completed, completed | Workflow card |
| Proposed action and tool | Approval pending, example approval, tool running, tool result | Gate, then tool-history entry |
| Reactive Companion | Question/submitted operation, then answer with citation/completed operation | Question, then answer |
| Suggested reply and sentiment | Example reply options and sentiment | Replies, then sentiment indicator |
| Wrap-up | Example conversation summary | Summary view |

The authored checkpoint list determines the final count. Its event order must
form one consistent fictional story. Each row may span multiple checkpoints;
do not collapse pending and completed builds into one click. Other failure or
translation examples remain covered by the existing catalog/director and can
be added as future guided walkthroughs.

## Architecture and data flow

### Existing implementation to reuse

Paths below are relative to the repository root:

- `frontend/src/demo-mode/director/DemoPortalApp.tsx`: current unrestricted director
  buttons and the production `CockpitGrid` mount at `/demo.html`.
- `frontend/src/demo-mode/director/useDemoDirector.ts`: creates a mock
  `HeadlessCompanionClient`, emits `companion_event_v1` envelopes, and folds
  host chrome. Its random-access actions and uncancelled delayed callbacks
  are not a safe Back/Advance implementation.
- `frontend/src/hosts/catalog/useScenarioClient.ts`: replays a fixture stream
  into a fresh mock Kit client. Reuse this replay pattern.
- `frontend/src/state/conversationState.ts` and `companionState.ts`: existing
  host fold and Kit-backed assistance state/selectors.
- `frontend/src/cockpit/assist/AssistPanel.tsx`: currently owns its selected
  lower tab. It needs an optional presentation-only target for guided steps.
- `frontend/src/cockpit/assist/proactive/ProactiveFeed.tsx` and
  `reactive/ReactiveChat.tsx`: existing renderers to target, not duplicate.

### Implemented frontend additions

The contract/compiler and selected pack live under `frontend/src/demo-mode/`.
Neutral fixtures are in `packs/`; `guided/` contains `useGuidedDemo.ts`,
`GuidedDemoControls.tsx`, and colocated tests. `GuidedAgentApp.tsx` mounts the
local mode switch and cockpit; `guided-main.tsx` owns its standalone entry.
The waiting-room Agent view links to it. The catalog renders the same host.
The future paired Agent host must supply validated call state; the current
`liveCallBusy` guard is tested as a prop, not wired to a real session. The
Caller host never receives the guided controls or assistance content.

```text
Live: BFF events ────────────────> live Kit client ─┐
                                                 ├─> existing cockpit
Demo: checkpoint event prefix ──> mock Kit client ─┘
      checkpoint target ──────────────────────────> presentation highlight
```

Only one source supplies the visible assistance state at a time. No new
service endpoints, Kit payload fields, or provider configuration are needed.
Initial testing uses the existing demo/catalog hosts; integration with the
paired live host depends on the full BFF work and its current session contract.

### Local walkthrough model

TypeScript metadata, separate from the wire contract (abridged):

```ts
type DemoSurface =
  | "transcript" | "guidance" | "workflow" | "gate" | "tools"
  | "reactive" | "replies" | "sentiment" | "summary";

interface DemoCheckpoint {
  id: string;
  title: string;
  events: readonly CompanionEnvelopeV1[];
  target: { surface: DemoSurface; entityId?: string };
}

interface GuidedDemoScript {
  id: string;
  checkpoints: readonly DemoCheckpoint[];
}
```

`CompanionEnvelopeV1` comes from `@gecx/aa-companion`, unchanged. Each
checkpoint's events are the delta added at that checkpoint. The flattened
script has unique event IDs, increasing sequences, deterministic timestamps,
and one demo-only conversation ID. Updates retain the canonical entity IDs
needed for guidance, workflow, tool, and reactive-operation builds.

Use `entityId` when targeting an individual card, message, or tool entry;
singleton displays can target their region. IDs refer to the canonical
rendered entity, never a fragile CSS position. Validate that every checkpoint
target resolves after its events are applied. Presentation targets remain
host props and must never be sent to the BFF or added to Kit envelopes.

### Navigation and replay

The checkpoint index is the navigation state. For checkpoint K, replay all
events from checkpoints 0 through K into a fresh mock client and fold the
same prefix for chrome. Back reconstructs that prefix rather than emitting
inverse events or mutating the Kit reducer. Later messages, approvals, tool
results, counters, and highlights disappear from the restored state.

Use explicit checkpoints for pending and completed states, with no timer-driven
progression. Coalesce or ignore additional Advance clicks until the selected
checkpoint and target have rendered, preventing double-clicks from skipping
a build. Returning Back and then Advance reproduces the same IDs and content.
Replaying does not resend actions or trigger side effects.

On Back, Restart, mode exit, or unmount, unsubscribe and disconnect the old
client and invalidate its generation. Any incidental asynchronous work must
be cancelled or ignored when its generation is stale. Do not reuse the current
director's `setTimeout` callbacks for the guided path.

### Live/Demo boundary and failure behavior

- Default to Live. If live configuration is unavailable, show it as unavailable
  and let the agent explicitly choose Demo; never silently substitute examples.
- Disable entry to Demo during a real pending or active call. Explain that the
  call must end first. Entering Demo does not secretly end or alter a call.
- In Demo, do not claim a seat, offer/accept a real call, acquire a microphone,
  connect provider media/events, or submit Kit commands/feedback to a live BFF.
  Retain only host session maintenance that existing admission rules require.
- Leaving Demo removes its client, events, highlights, and local view state.
  Re-enter Live through the host's normal validated session/state loading;
  never reuse the sample conversation ID or show stale example output as live.
- An invalid script or unresolved target stops advancement with a local demo
  error and Restart/Exit options. It cannot fall through to a live transport.

## Invariants

1. Shipped leave-behinds use a real Companion by default. Guided examples do
   not satisfy live acceptance or imply that every displayed feature is enabled.
2. Back/Advance is deterministic and traverses every authored build in order.
3. The existing cards, Kit reducer, and `companion_event_v1` contract are shared
   between sources; no parallel demo rendering or provider schema is introduced.
4. Demo navigation and card inspection cannot perform live actions or append
   to live conversation history, even after reset, unmount, or mode changes.
5. The current target is visible and identifiable without color alone. Demo
   highlighting and tab control leave ordinary live behavior unchanged.
6. Default guided fixtures contain no Optum branding, customer-specific tools,
   policy content, resource identifiers, or real customer data.

## Verification

These requirements cover both the local slice and later live integration.
Completed local evidence is recorded below; live acceptance remains outstanding.

| Claim | Proof method and target |
|---|---|
| Ordered builds and replay | New `useGuidedDemo.test.tsx`: advance every checkpoint, compare Kit/chrome state to its expected prefix, then Back/Advance and compare again |
| Stable updates and correlations | New `guidedDemoScript.test.ts`: unique event IDs/sequences, shared demo conversation, canonical update identities, operation/tool linkage, and resolvable targets at every checkpoint |
| No skipped builds or stale callbacks | Hook tests with rapid clicks and fake timers across Back, Restart, exit, and unmount; exactly one committed transition and no subsequent stale writes |
| Correct controls and highlights | `GuidedAgentApp.test.tsx`: first/last disabled states, title/count, current marker, selected tab, and previous highlight removal |
| Live isolation | Agent-host integration tests: refuse switches during real calls; instrument live Kit commands, event/media connection factories, and microphone access to fail on demo invocation; verify normal Live re-entry |
| Existing behavior preserved | Existing `DemoPortalApp.test.tsx`, catalog action tests, and Kit reducer tests remain green; tests of new optional cockpit props preserve default behavior |
| Desktop usability | Browser rehearsal at `/guided.html?mode=demo` and the catalog, retaining `/demo.html`: traverse every build, Back through a workflow/tool/answer, Restart, inspect scroll targets and keyboard focus, then verify the paired Agent surface after integration |
| Real Companion still ships | Separate protected two-browser live acceptance after the BFF and versioned Companion configuration are integrated; guided-mode checks cannot substitute |

### Local implementation evidence — 2026-08-28

- Fourteen checkpoints replay 24 canonical Kit envelopes for one fictional
  delayed-delivery conversation. No Kit schema or backend changes.
- The initial 52 frontend tests covered prefix replay forward/backward,
  stable updates, one target per step, reset, double-click coalescing, local
  busy-call guard, cleanup, and no live client connection/ask/fetch.
- Desktop browser rehearsal reached all 14 steps with the current target
  visible in its owning panel. Tool/answer builds, Back, mode exit/re-entry,
  and Restart were checked. Read-only chat disables automatic turn anchoring;
  target scrolling runs after layout without moving keyboard focus.
- Frontend lint, unused-code check, source typecheck, and Vite build pass.
  Existing font-import and chunk-size build warnings remain. The repository
  theme-drift check is a pre-existing failure, not bypassed by this slice.
- Real session re-entry, cookie/tab ownership, audio, provider events, and
  paired live-call acceptance remain unimplemented integration work.

The pack consolidation passes 65 frontend tests, including an independently
configured two-step scenario, invalid-pack errors, selected-pack rendering,
and deterministic compilation. Lint, knip, typecheck, and production build
also pass. The existing 14-step walkthrough, catalog, and unrestricted
director were verified in the browser after moving their source. The durable
authoring contract and release checklist are in
[`frontend/src/demo-mode/README.md`](../../frontend/src/demo-mode/README.md).

Frontend-only commands from the repository root, while backend work is paused:

```bash
make frontend-lint frontend-test frontend-knip
fnm exec --using "$(cat .node-version)" npm --prefix frontend run typecheck:source
(cd frontend && fnm exec --using "$(cat ../.node-version)" npm exec -- vite build)
make repo-check
git diff --check
```

Full implementation release verification remains `make ci`, plus the named
browser and live checks. The existing sibling theme-drift gate must be resolved
through the design-system work; do not suppress it to declare this mode ready.
