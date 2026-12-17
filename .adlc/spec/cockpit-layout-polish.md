# Cockpit layout polish

**Status:** draft · **Scope:** approved · **Owner:** Bobby · **Roadmap:** [entry](../roadmap/voice-pilot-port-candidates.md)

---

## Definition of done

Shared cockpit and transcript layout plus a safe serving-revision field and header display. Every quoted acceptance condition has its named evidence.
Run `make check` and `make ci` on the implementation candidate. This spec
authorizes no deployment. Browser, listening, and live-provider checks are
on-demand evidence, not new repository gates; they cannot be claimed from
unit tests. Keep unmet acceptance conditions unverified.

**Proof types:** Code. Runtime stage: local candidate build; no cloud release.
Any listening or live-provider acceptance remains separate evidence.

---

## Summary

Make human conversation spacing compact and predictable, bound long call controls without hiding Replay options, and show which application revision served the page.

---

## Assumptions

1. `HumanThread.tsx` wraps assistant-ui slots, while inherited theme margins and the underlying thread layout add spacing. Local overrides must remain scoped to the human thread.
2. `CockpitView.tsx` deliberately gives controls visible overflow for Replay options. Adding scroll to that same outer element would clip the menu.
3. The host supplies headers, and no serving-revision field is currently wired into them. A frontend build label alone cannot identify the gateway revision actually serving it.

---

## Scope

### Req matrix

Quoted from [scope](../deliverable/scope.md); scope wins if they differ.

| Req | Type | Shall | Acceptance | Verified |
|---|---|---|---|---|
| `36-human-thread-spacing` | Code | The human conversation thread shall use compact spacing without inherited margins or placeholder heights | Agent and caller turns have no inherited 24px margins or 200px placeholder; agent bubbles are width-capped | Verified 2026-09-16: unlayered `.gecx-human-thread` overrides in `frontend/src/styles/app.css` zero the vendored 24px turn margins and 200px intrinsic placeholders and swap the 72px user-turn grid for a capped flex row; `make check` frontend lane (466 tests) passes; the small-height catalog inspection remains an on-demand browser check. |
| `52-controls-panel-bounded` | Code | The cockpit shall bound the call controls panel height with its own scroll and reserve no fixed gutter beside agent bubbles, without clipping Replay's options popup | Long controls scroll inside their panel; Replay's options popup is fully visible; agent bubbles have no 72px minimum gutter | Verified 2026-09-16: `CockpitView` keeps the controls aside `overflow-visible`; `CallControlsView` owns one `min-h-0 flex-1 overflow-y-auto` scroller while the Replay playback strip (popup anchor) stays outside it; `make check` lanes pass; the popup-clipping check with long controls is an on-demand browser check. |
| `54-serving-revision-visible` | Code | The console header shall show the serving build revision | The header shows the revision the gateway reports, with a test | Verified 2026-09-16: `/api/healthz` returns `revision` from `K_REVISION` with `"local"` fallback (gateway tests `test_health.py` cover both); typed reader `frontend/src/api/health.ts`; `ServingRevisionLabel` renders the server value in console, paired, and guided headers — **not** the standalone Replay header (revised 2026-09-16: `api/health` is live-only and the replay-only source boundary correctly rejects it; the standalone host has no gateway revision to display). `ServingRevisionLabel.test.tsx` (3 tests) and host tests pass in `make check`/`make ci`. |

### Out of scope

The four `later` rows and deferred product/platform changes in scope remain
excluded. The voice pilot stays read-only.

---

## Architecture and data flow

**Human thread.** Apply structural spacing overrides through
`frontend/src/cockpit/transcript/HumanThread.tsx` and the relevant
`baseline/components/assistant-ui/thread.tsx` classes. Remove inherited
24px message margins, the 200px placeholder height, and the fixed 72px gutter
only for this human conversation surface. Cap agent bubble width using the
same token/layout conventions as caller bubbles. Preserve customer-left and
agent-right alignment, timestamps, copy controls, and transcript following.

**Controls.** Give the call-controls content its own bounded scrolling
container inside the left-column layout. Keep the Replay menu outside that
clipping region using the existing popup primitive or a portal. Use the shared
layout for live and Replay; retain the screen pop and optional CRM areas.

**Revision.** Add an optional `revision` string to the existing
`GET /api/healthz` response in `middleware/gateway/src/companion_gateway/main.py`,
preserving its `status` field and updating the host's typed response reader.
Use the deployment's revision identity (Cloud Run `K_REVISION`) with an
explicit local-development fallback. Render it unobtrusively in host headers,
including Replay. Do not expose environment contents, provider resource names,
or infrastructure credentials. Verify a server-provided value rather than
hardcoding a revision into JSX.

Keep these changes within the existing GECX tokens and component system.
The native assistance panel remains exclusively Google's UI in UIM mode.

---

## Invariants

1. Customer messages stay left; cockpit-driver messages stay right.
2. A scrolling controls panel cannot clip its Replay menu.
3. Structural thread fixes do not restyle the native Google assistant.
4. The revision label reflects server data rather than a stale browser build constant.

---

## Verification

| Req | Design mapping | Method |
|---|---|---|
| `36-human-thread-spacing` | Scoped human-thread layout | Thread component tests for alignment and width classes; inspect short/long messages with timestamps and copy controls in the catalog. |
| `52-controls-panel-bounded` | Bounded controls and non-clipped menu | Cockpit tests plus an on-demand small-height catalog/Replay check with long controls and the options menu open. |
| `54-serving-revision-visible` | Safe bootstrap revision and header | Gateway response test with a known revision and local fallback; host header tests using that response. |

### Deviations

| Assumption or design point | What turned out true | What was done | Disposition |
|---|---|---|---|
| The controls aside itself would be the scroll boundary | The aside also anchors Replay's upward-opening options popup, so making it `overflow-y-auto` would clip the menu | `CallControlsView` owns the inner scroller; the aside keeps `overflow-visible` and the playback strip sits outside the scroller | Resolved in implementation; the on-demand small-height Replay check is still pending a browser pass |
| The vendored theme's 24px turn margins could be beaten by utilities | Unlayered theme rules outrank layered utilities | Unlayered overrides scoped to `.gecx-human-thread` in `app.css` | Resolved; native UIM surfaces untouched |
