# Cockpit UI and design system

Current presentation follows the [cockpit requirements](../../docs/requirements/cockpit-presentation.md)
and [shared cockpit spec](shared-cockpit-presentation.md); they supersede conflicting layout details below.

## Summary

Define how the console's UI is structured, styled, and visually verified so
that presentation is an intentional system rather than accumulated styling.
This spec encodes the process proven in `cx-agent-custom-widget` and the
structural lessons from the Optum portal audit. It owns UI architecture and
styling policy; product behavior stays with the runtime specs.

## Vocabulary

Google Agent Assist terms are canonical and must not be inverted:

- **Proactive** assistance is pushed to the agent unprompted: guidance,
  suggested actions, smart replies, sentiment, summaries. It renders as
  typed cards in a feed.
- **Reactive** assistance is agent-initiated: the agent asks a question in a
  chat surface with a composer and receives an answer with citations.

## Cockpit structure

The console page is a three-panel cockpit inside a single CSS grid:

- Left: conversation controls and lifecycle status.
- Center: the human transcript.
- Right: the Agent Assist workspace, split between the proactive feed and the
  reactive chat.

**The right panel is the product; the left and center panels are chrome
this console adds.** The Agent Assist workspace must function with no
composer, no controls panel, and a transcript it does not own — in real
deployments the assist surface embeds beside an existing agent desktop.
Nothing in the workspace may depend on the other panels existing.

**Turn input is a transport property, never an assumption.** Voice calls
have no composer (the transcript streams in the background); text
transports may be owned by an external chat service that delivers turns
directly to the backend. Composer availability is configured per speaker —
interactive, readonly, or hidden — and no functionality may be reachable
only through a composer.

Structural rules, each one a direct fix for an audited defect in the source
portal:

1. The page header is a row of the same grid as the panels. No pane sizes
   itself with a viewport calculation that hardcodes another element's
   height (the source portal's `calc(100dvh - 3.5625rem)`).
2. Each panel owns exactly one scroll container — or is divided into
   explicit, deliberately sized regions (fixed or user-resizable), each
   owning exactly one. Scrollers are never nested inside scrollers (the
   source portal needed six nested containers to scroll one transcript).
   The Agent Assist panel follows the product simulator: the proactive
   feed stacked above the reactive chat with a resizable divider.
3. CSS never targets bare HTML elements by position. Styling attaches to
   the component that owns it; a JSX restructure must not silently change
   appearance (the source portal had ~29 position-coupled rules).
4. Panel dimensions come from tokens or intrinsic content, not per-panel
   magic numbers, and are declared in one place.

## Component decomposition

- Every Agent Assist payload type renders through its own component,
  registered in a single type-to-component map. No monolithic card that
  branches internally per suggestion type (the source portal's 633-line
  `ProactiveAssist.tsx` is the anti-pattern).
- These per-type components are the stable visual definition of Agent
  Assist surfaces: future demos consume them rather than re-inventing
  presentation.
- The transcript and the reactive chat are built on the stock assistant-ui
  starter kit with additive slots, reusing the baseline pattern from
  `cx-agent-custom-widget`. The proactive feed is not a chat and is
  deliberately hand-rolled.
- The transcript is a human/human thread and **both speakers render
  encapsulated** (decision 2026-08-27): the `gecx-human-thread` marker
  opts out of the theme's virtual-agent rail, and agent turns carry the
  same structural bubble the user side has — left-aligned, fit to
  content (`HumanThread` owns this, tokens only). Brand tinting of
  either bubble belongs to the design system.
- The product's Agent Assist simulator is the presentation reference for
  product-shaped surfaces: per-speaker composers (one labeled input per
  participant) and the stacked assist split are adopted from it. Where the
  cockpit deliberately diverges (e.g. feed versus carousel), the decision
  is recorded with its reason.
- Model-authored text renders through a markdown pipeline; raw markdown
  punctuation shown to the user is a defect.
- Provider failure, truncation, and unsupported-content states are distinct
  visible states, never coalesced into one error surface.

## Live translation in the transcript

The product's live-translation feature (a configured generator with
agent-target and customer-target languages) translates every turn in both
directions on chat and voice, rendering in the main conversation pane.
The console's rendering, adopted from the product simulator:

- The original utterance is transcript truth and stays primary — never
  replaced, reordered, or demoted.
- The translation renders **inside the same turn bubble**, below a
  hairline divider with a tiny uppercase label (`Translation · <lang>`,
  Languages icon). Both speakers get the identical anatomy.
- Pending state — the turn has arrived, its translation has not — shows
  a spinner in place of the translated text. Failure shows a quiet
  "Translation unavailable." line; the turn itself is unaffected.
- Implementation seam: the baseline thread's additive `MessageTail` slot
  renders `TurnTranslation`, which reads a view-model object from the
  message's metadata. That metadata is the join point where the chrome
  fold attaches translation facts to turns; the card gallery carries a
  translated mini-thread specimen as the design surface.
- The wire contract is the kit's to define (gap G14): the kit carries translation facts correlated to the source
  utterance; the host joins them onto its transcript.

## Portal chrome primitives

From the 2026-08-28 mockup review. The review's finding: the mockup's
look was almost entirely expressible in the existing token vocabulary —
one token pair was added upstream
(`errorContainer`/`onErrorContainer` → `--destructive-container`,
design-system-gecx 1.4.0); everything else is structure, built once in
`frontend/src/cockpit/chrome/primitives.tsx` and composed from tokens:

- **Panels are cards on a canvas**: the page ground is the muted canvas
  token; each panel is a rounded card surface with raised elevation and
  a border. No shared panel dividers.
- **PanelHeader**: optional overline (tiny uppercase muted) above a bold
  title, optional status dot, right-side slot. The transcript's header
  uses the tinted variant (accent token) and carries the lifecycle
  **StatusChip**; the app header carries identity only.
- **StatBox**: bordered label/value tile (events, turns, voice streams).
- **EmptyState**: icon circle on the secondary tint + bold title + muted
  subtitle — the one empty pattern every region uses. The guidance
  feed's empty region wraps it in a dashed rounded container; the
  transcript's empty state replaces the assistant welcome (the greeting
  belongs to the reactive chat, never the human conversation).
- **Quick-action rows**: the reactive welcome renders full-width rows —
  icon circle (secondary tint) + title + muted subtitle — not pill
  chips.
- **Switcher**: segmented pill with per-view icons; the active segment
  is a card surface with primary text.
- **Tonal destructive**: "End conversation" uses the
  `--destructive-container` pair, never full-strength destructive at
  rest.
- Content rules hold: no assignment-portal language (accept/available/
  instance) — this is a single-operator console.

Nit round 2026-08-28 (dial-in decisions):

- **Layout is 20/40/40**; the left column stacks the **CRM panel**
  (~70%, `CrmPanel` — synthetic member context, placeholder-only, no
  live system; it exists to demonstrate the true embedding shape) over
  the compact **conversation controls** (stage/modality/events/turns as
  a 2×2 StatBox cluster directly above the lifecycle buttons — facts
  and actions read as one block).
- **The title is a real chrome bar** (card surface, border); panels sit
  inside the canvas below it. Every top panel header is the same fixed
  height and aligns across columns; the Agent Assist header docks the
  sentiment pill (the switcher carries tabs only).
- **The transcript composer docks to the panel bottom** even when the
  thread is empty (baseline thread's `emptyLayout="docked"`); the
  reactive chat keeps the centered new-chat layout.
- **Grey ground under white cards** is the blocking rule: the guidance
  feed, tool history, and summary regions use the muted token as ground
  so cards (card surface + raised elevation) read as blocks. The
  transcript stays a light surface (bubbles carry their own tint).
- Card interiors tightened one notch (p-3, one-step section rhythm) —
  spacing before font-size changes; the type ramp is still the gecx
  pass's decision.

Cards are planned against a full-screen cockpit on an 11-inch laptop
viewport (1366×768) so mounting never surprises:

- The assist rail is `minmax(22rem, 26rem)`; every card is designed at
  that width and never assumes more.
- A collapsed card's height budget is **14rem** (`max-h-56`) — roughly
  three cards visible in the rail at once. Content beyond the budget
  clamps with a fade and an explicit **Show more** expand; a warning line
  about shortened content is never shown (the normalizer bounds what
  arrives; the card bounds what shows).
- Fixed-height chrome (the switcher bar, composers) is measured in the
  budget; the transcript and feed take the remainder through the grid's
  `minmax(0, 1fr)` rows.

## Styling policy

- Build order is fixed: components land stock-first (shadcn/ui defaults on
  neutral tokens, zero brand styling), are reviewed in the catalog, and only
  then receive the GECX theme.
- `design-system-gecx` v1.0.0 is the only brand source. This repository
  vendors its generated artifacts and applies theme classes; it never
  authors hex colors, radii, type scales, shadows, z-indices, or motion
  values. Missing tokens are added upstream, rebuilt, and re-vendored.
- Contract tests enforce the boundary: no hex colors or font families in
  repository-authored CSS, and vendored artifacts carry a drift check
  against their generation source.

## Demo portal host

`/demo.html` (`make demo`) is the full-viewport cockpit with a director
bar above it — the click-through and design-validation surface. Every
director button injects real `companion_event_v1` envelopes into a
mock-transport kit client, so the demo exercises exactly the production
rendering path, including timed behaviors: pending translations
resolving, tools running to completion, the reactive thinking state.
The bar is demo chrome and exists only in this host; the customer host
(`index.html`) stays clean and gains the live BFF transport in the text
slice. The gecx design-up pass (type ramp with the 11px floor, button
behaviors, motion) is reviewed against this host at full size.

## Catalog

A fixture-driven catalog host is the canonical visual surface:

- Typed fixtures derived from the browser event contract render every
  screen, lifecycle state, and payload type side by side, with no network.
- The catalog carries theme toggles (stock, GECX, dark, GECX dark).
- Visual decisions — including whether the proactive feed pages or stacks,
  density, and depth — are made against the catalog, not the live console,
  and recorded in the design-system decision log when they change brand.

## Acceptance

1. The catalog renders every lifecycle state and every payload type of the
   browser event contract from fixtures, in all four theme states.
2. Repository-authored CSS contains no brand values, verified by contract
   test.
3. The cockpit grid satisfies the structural rules above, verified by
   inspection of the rendered page (one scroll container per panel, header
   participates in the grid).
4. Reactive answers render markdown correctly.
5. A payload type added to the contract without a registered component
   fails the frontend build or its contract test, not silently at runtime.
