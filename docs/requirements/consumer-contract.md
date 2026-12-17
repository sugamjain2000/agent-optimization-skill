# Agent Assist console — delivered features and fixtures

What the console delivers, in one register: the feature areas below are the
"same experience every time" list, the fixtures are the payload each feature
plays, and the last section is how a consumer takes it.

The document also ships inside the `replay-hosts` vendored unit, landing at
`<dest>/contract/consumer-contract.md`: a consumer's copy is the contract *of
the commit it pinned*, and `vendor-check` reports drift between the copy and
the pin the same way it reports code drift. References out of this file go by
absolute URL, never relative path — a consumer's copy has no sibling checkout.

## The three kinds of statement

- **Feature** — a named guarantee every render exposes. Features are
  identical across every surface this contract covers.
- **Fixture** — the payload a feature plays: packs, customer cards, journey
  sessions, themes, cue bundles. Fixtures vary per demo; features do not.
- **Rule** — a binding statement about how a feature is composed or consumed.

"For the most part identical" now has an answer: identical in **features**,
variable in **fixtures** and in **declared permutations**. Anything else that
differs between two renders of the same pin is drift.

## Surfaces

Surface permutations: a deployment declares its surface once in `[surface]`
configuration; the gateway stamps it as `gecx:*` meta tags on every served
page (`stamp_surface_metas`, `Cache-Control: no-cache`); hosts read them
synchronously before hydration through `surfaceFlags()` and
`resolveCompanionUi()`. One build serves every permutation; the registry is
closed. These flags govern every surface — live, replay, paired — not one
page.

### The flags

| Surface | Flag | Values |
|---|---|---|
| Assist renderer | `gecx:companion-ui` | `uim` (the real Google module) · `react` (the dormant React cockpit) |
| Message composer | `gecx:composers` | `both` · `agent-only` · `none` |
| Call transport | `gecx:transport` | `chooser` · `browser` · `paired` · `phone` |
| Seating | `gecx:seating` | `paired` · `single-player` |

### The rules

- A deployment declares its surface once in configuration; a second build is
  never required to change surfaces.
- The registry is closed: a new flag is a schema field in
  `surfaceFlags`/`companionUi`, a stamped meta, and a row in the table above
  — never a free-form name.
- Each flag resolves in this order: explicit host override → persisted
  operator choice → served meta → embedded build default → the flag's safe
  fallback. Unknown values fall back; they never fail the surface.
- Stamped metas are served `no-cache`, so a deployment change never serves a
  stale surface.
- The registry is upstream-owned. A consumer needing a new flag lands it in
  the console first — schema field, stamped meta, a row here — and takes it
  by sync. A consumer never invents a private surface-selection mechanism;
  variation not expressed through this registry is drift.
- A consumer may pin any registered value (served meta or explicit host
  override) and may leave everything at defaults; it never leaves a surface
  selection to chance, and cannot register a value upstream does not know.

## The cockpit

The shared chrome rules — they bind the cockpit on live and replay alike. The
full anatomy register is
[cockpit-presentation.md](https://github.com/cloud-gtm/agent-assist-demo-console/blob/main/docs/requirements/cockpit-presentation.md); the table is the agreed
shape.

| Part | The rule |
|---|---|
| Layout | Three columns — customer context left, human conversation centre, guidance right; independent scroll; 20/40/40 start |
| Assist column | The real Google module fills it — never the whole stage; only host loading/error/retry surrounds it |
| Call controls | Call state and transport live here: live buttons act on a live call; on a replay surface the same area carries the replay transport ("Replay" plus Back / Advance / Restart / tape play-pause), with live buttons visible and disabled with recorded call facts |
| Transcript | The human conversation, checkpointed; on replay it folds forward on the playback cursor |
| Message composer | Renders per the `composers` surface flag; read-only on replay — recorded approval is the only enabled tool action |
| Customer panel | The CRM card; replaced only through the declared `customerPanel` slot, with declared content built from the vendored kit and pack data |
| Screen pop | The incoming-contact card; populated from pack or context fixtures |
| Theme | The module and chrome follow the cockpit theme, including changes after mount |
| Stable selectors | The contract surfaces carry `data-testid` names from `frontend/src/cockpit/testids.ts` (cockpit, cockpit-header, customer-panel, call-controls, transcript, assist-panel, composer-caller, composer-agent, replay-playback, uim-assist-panel, replay-status). Drivers target these names, never classes or copy; the names are contract surface, not implementation detail |

## Companion Replay

A compiled pack folded into the canonical prefix and rendered by the vendored
cockpit — no live provider anywhere on the surface.

### Features

| Feature | Guarantee |
|---|---|
| Live/replay parity | Replay renders the same visible cockpit components; it supplies recorded state, never a different design |
| One cursor | Tape beat `i` is recording checkpoint `i`: advance/back/restart folds the transcript and seeks the tape to the beat-end boundary together; a playing tape advances the transcript checkpoint by checkpoint; a stale status answer never moves the fold |
| Rewind | Backward seek or restart remounts the module; the runtime re-delivers only the surviving prefix — never future events, never duplicated history |
| Replay transport | Back / Advance / Restart plus tape play-pause inside the call-controls panel |
| Replay identification | "Replay" plus its controls inside the call-controls transport — no separate disclosure chrome; the pack's disclaimer renders in the footer when authored |
| Contained failure | A module session failure renders inside the assist column while the cockpit stays up; a missing runtime fails the surface, it never silently substitutes |
| Read-only replay | Composers, editing, feedback and live actions disabled |
| Canonical prefix | Folded state derives from exactly the recorded prefix; rewind never exposes future events |
| Library selector | A build with more than one pack offers a selector that loads the chosen pack's paused opening without resetting host state |
| Replay engine | `ReplaySurface` runs the surface: library fetch, artifact load, UIM-runtime probe, selector UI, named errors and retry — consumers never re-implement them |
| Provider isolation | No live provider or live-runtime calls; the notifier, token mint, proxy and tape controls are replay-local |
| Module swap | Both renderers ship in every consumer; `gecx:companion-ui` selects between them as a declared permutation — a redeploy, not an in-app toggle |

### The three replay-shaped surfaces

Same word, three machines. Name them before they drift:

- **Companion Replay** — the subject of this contract: compiled pack,
  canonical prefix, vendored cockpit.
- **Smoke replay** — an envelope tape delivered over the *live* notifier into
  a live cockpit session (the voice pilot's internal tape tool). A test
  surface, not a demo surface: named non-goal *today*. The pilot is expected
  to join this distribution later — at which point its tape becomes a
  Companion Replay pack and this contract binds it. Until then it must not be
  shown as Companion Replay.
- **Live** — the real provider path; its rules live in the gateway, frontend
  and provider registers.

### Authoring

Content is built, not discovered. Replay packs are authored fixtures produced
by the documented, repeatable steps in
[the Replay guide](https://github.com/cloud-gtm/agent-assist-demo-console/blob/main/docs/guides/companion-replay.md); when the replay service changes how
content is built, the *steps* change in that doc — a consumer rebuilds
content by running the pipeline at its pin, never by re-deriving it. A build
step that only exists in someone's memory is a defect in the same class as a
missing rule.

## Cues

The CueService (`middleware/gateway/src/companion_gateway/cues/`): a
deterministic cue layer on the *live* leg — real voice and STT keep running,
upstream Pub/Sub and inline suggestions are suppressed, and authored
single-word cues fire canonical events to both the React cockpit and the UIM
notifier. Cue bundles are authored YAML fixtures — one `*.yaml` per story in
a library directory inside the build
(`<build>/live-companion/cue-bundles/`), selected by `[cues] library` the way
`[replay] library` selects its packs; `[cues] default_bundle` picks the
active bundle at boot and the watermark switches at runtime. Unset falls
back to the gateway package's bundled examples (`cues/bundles/*.yaml`).
Authoring rules live in the service's README, under the same
author-a-few-files rule as replay packs.

| Part | The rule |
|---|---|
| Trigger matching | Deterministic single-word cues match against live STT; no model decides |
| Event emission | Matched cues emit the canonical suggestion/guidance events — React cockpit and UIM notifier receive the same shapes a live provider would send |
| Progression | Sequential gating through `after_rule_id`; cues fire in authored order |
| Isolation | State is per call; one call's cues never bleed into another |
| Manual trigger | A presenter can fire a cue by hand when the word does not land |
| Availability | Console-only today — a consumer adopts it when it vendors a live leg; its footer toggle is a candidate surface flag when that happens |

## What this does not cover

- **Portal chrome** — the launcher, picker, journey bar and storefront are
  `gecx-executive-demo` machinery, governed by that repository's own docs.
- **The live provider path** — gateway, frontend and provider registers own
  it; this contract names only where replay and cues touch it.
- **Smoke replay** — see the taxonomy above.

## Fixtures

Mechanically: what ships, what a consumer supplies, what never travels.

### Ships in the vendored units

| Unit | Contents |
|---|---|
| `replay` | Compiler and immutable service (`companion_replay`), canonical event/recording DTOs, the Kit replay client (canonical reducer, recording validator, module adapter), and `uim_runtime` — the replay-local notifier, token mint, proxy and tape player implementing the live connector contract |
| `replay-hosts` | `CockpitView` and the cockpit tree, `ReplaySurface` (the engine), `ReplayUimCockpit` + `ReplayUimCockpitView`, `RecordingPlayer`(+`View`), `PresentationPlayer`(+`View`), the guided transport and replay call controls, `replayApi`/`uimApi` clients, the `surfaceFlags` registry, the baseline UI kit and theme plumbing, this contract |
| `library` | Optional instruction, guidance and tool patterns (`demo-build/reusable-assets`) |

### The consumer supplies

- **Packs**: `manifest.json`, `frames.json` (v2), optional `playback.json`,
  `checklist.json` and a `replay-library.json`, compiled and validated by the
  service before readiness. Pack UUIDs are generated once and never
  regenerated during builds.
- **API composition**: the replay router and UIM runtime mounted in its own
  API (token, proxy, tape controls, Socket.IO) — mechanical wiring, not
  authored behavior; `gecx-executive-demo`'s `shell/api/src/main.py` is the
  reference.
- **Slot inputs**: the host's own chrome and data — journey state, handoff
  context, continuation targets — through the slot table below.
- **Styling and resolution**: Tailwind source scanning over the copy, the
  standard shadcn semantic tokens plus `--scrim`/`--scrim-foreground` and GECX
  typography/elevation tokens, and an explicit `@/` resolution for the
  vendored imports.
- **Dependencies**: React, assistant-ui and the existing frontend dependency
  set installed against its own lockfile.

### Never ships, never supplied

- Live gateway or provider coupling on a replay surface.
- A consumer-composed module outside the vendored host.
- A second playback fold to observe the vendored one.
- A hand-trimmed or hand-edited copy of a vendored path (local fixes are the
  sanctioned exception — they show as drift and are upstreamed or dropped at
  the next sync).

## How a consumer takes it

A consumer mounts the vendored composed host and supplies declared inputs
through slots. It does not compose the Google module into its own stage, own
a second playback cursor, or rebuild the transport. Consumer code outside a
declared slot is drift — `vendor-check` can only see it when the composition
is vendored, which is why it is.

The vendored entrypoint is `ReplaySurface` at
`src/hosts/replay/ReplaySurface.tsx` inside the `replay-hosts` copy. The
composed cockpit is `ReplayUimCockpit`; a host that keeps journey state above
the player mounts `ReplayUimCockpitView` with its own `useGuidedDemo` value —
the same split `RecordingPlayer` / `RecordingPlayerView` and
`PresentationPlayer` / `PresentationPlayerView` already use.

| Part | The rule |
|---|---|
| Composed host | The UIM surface renders through the vendored `ReplayUimCockpit` — or `ReplayUimCockpitView` with a host-owned cursor. A consumer never mounts the Google module into its own stage or rebuilds the composition. |
| Playback cursor | A host keeping journey state owns exactly one `useGuidedDemo` fold and passes it to `ReplayUimCockpitView`; it never mounts a second playback hook to inspect the first's position. |
| Injection points | Consumer injection happens only through the declared slots below. |
| Journey chrome | Rides on vendored state: the host exposes terminal state (`playback.assist.summary`) to a host-owned cursor; what a consumer does with it — a reset control, nothing — is slot content. The module's own end-of-call summary UX ships in the gstatic bundle and is not consumer-authored; there is no post-call continuation control in the contract. |

### Slots are inputs, not latitude

| Slot | Carries |
|---|---|
| `header` | Workspace title bar, status, host actions |
| `footer` | Replaces the default pack-disclaimer strip when supplied |
| `customerPanel` | Replaces the left CRM column entirely when supplied. Custom content here is *declared*: built from the vendored kit and pack/context data, not new machinery — a consumer that needs a different left column follows this rule or takes the need upstream. |
| `contextPanel` | Content above the transcript (handoff capture, journey context) |
| `presentationFocus` | The surface a scripted interaction highlights |
| `navigationExtra` | Extra controls inside the transport's Options popover (journey actions, host commands). The demo selector itself is vendored |
| `banner` | Consumer chrome above the cockpit (journey controls, context actions) |

### Enforcement

Documentation first. The contract ships inside the unit *because* that is the
enforcement an agent or developer in a consumer repo actually reads: the copy
under `agent-assist/hosts/contract/` is the pointer that says what is
available, what is fixed, and where a change must land. `vendor-check` covers
drift in the copy itself. A mechanical composition scan (flag `mountUim`,
`useGuidedDemo` or cockpit composition outside vendored roots) is a
sanctioned *optional* check a consumer may add — useful as a discovery aid —
but no gate requires it today.
