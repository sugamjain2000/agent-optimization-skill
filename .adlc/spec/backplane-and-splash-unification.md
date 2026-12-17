# Backplane operator view and customer splash unification

**Status:** complete · **Owner:** Bobby · **From:** [requirements](../deliverable/requirements.md)

---

## Definition of done

- **Kind of work:** Unify the customer-facing splash screen (`RoomPreview.tsx`) with an operator `BackplaneView.tsx` (modeled after `gecx-portal`'s `BackplaneMonitorView`) that houses all surface/renderer toggles (`seating`, `transport`, `composers`, `AssistView`) and the Post-Call Firestore Archive & Gemini QA Judge inspector (`/api/v1/call-archives`).
- **Moves:** Delivers `63-customer-splash-and-backplane-toggle` and `64-backplane-surface-config-and-qa-judge` in [requirements.md](../deliverable/requirements.md).
- **Checks:** `make check LANES=all`. Runtime stage: local (`make check LANES=all`).
- **Proof types the rows may claim:** Code.
- **Not verified here:** Live Cloud Run multi-user latency.
- **Verify scripts:** None.

---

## Summary

Keep the main landing/waiting-room screen (`RoomPreview.tsx`) clean and customer-ready (`Be the Caller` / `Be the Agent` or `Open Solo Presenter Console`) by moving all technical demo toggles (`AssistViewSelector`, `seating`, `transport`, `composers`, and standalone/replay/catalog launchers) behind a top-bar **`Backplane`** button. Inside `Backplane`, operators can:
1. **Configure & Save Surface Settings** (`Surface & Experience Setup` tab), which persists to `localStorage` (`storeSurfaceFlag` + `storeCompanionUi`) and immediately updates the main splash screen upon saving.
2. **Inspect Post-Call Firestore Archives & Gemini QA Judge Evaluations** (`Call History & QA Judge` tab), rendering `CompletedCallBundle` records (`overall_score`, `guidance_relevance_score`, `grounding_faithfulness_score`, `tool_accuracy_score`, `summary_rationale`, `findings[]`, and full `transcript[]`) from `GET /api/v1/call-archives` and triggering on-demand evaluation via `POST /api/v1/call-archives/{call_id}/evaluate`.

---

## Assumptions

1. **`surfaceFlags` and `useAssistView` persist in `localStorage`** — Verified in `frontend/src/hosts/replay/surfaceFlags.ts` (`storeSurfaceFlag`) and `frontend/src/cockpit/assist/useAssistView.ts` (`onRendererChange`).
2. **Post-call archive and evaluation endpoints exist at `/api/v1/call-archives`** — Verified in `middleware/gateway/src/companion_gateway/judge/routes.py` (`GET /api/v1/call-archives`, `GET /api/v1/call-archives/{call_id}`, `POST /api/v1/call-archives/{call_id}/evaluate`).

---

## Requirements

- `63-customer-splash-and-backplane-toggle` — [requirements › Later](../deliverable/requirements.md#later)
- `64-backplane-surface-config-and-qa-judge` — [requirements › Later](../deliverable/requirements.md#later)

### Not in this change

- **Backend schema changes** — Uses existing `/api/v1/demo` and `/api/v1/call-archives` endpoints.

---

## Architecture and data flow

```text
RoomPreview (Customer-Ready Splash)
  ├─ Top Bar: Brand · Active Package │ Connection Chip │ [Backplane] │ Theme Toggle
  ├─ Paired Mode (seating="paired"):
  │    ├─ Card 1: Be the Caller (Join as Caller)
  │    └─ Card 2: Be the Agent (Join as Agent)
  └─ Single-Player Mode (seating="single-player"):
       └─ Solo Presenter Launch Card (/demo.html) + Backplane shortcut
  │
  ▼ (click "Backplane")
BackplaneView (Operator Control Plane)
  ├─ Tab 1: Surface & Experience Setup
  │    ├─ Assist UI Renderer (Custom React Kit vs. Google UI Modules gstatic)
  │    ├─ Seating Topology (Paired Two-Seat Room vs. Solo Presenter)
  │    ├─ Audio & Turn Transport (Browser Mic, Paired, Twilio Phone, Chooser)
  │    ├─ Transcript Composers (Both, Agent-Only, Audio-Only)
  │    ├─ Developer & Walkthrough Surfaces (/demo.html, /guided.html, /replay.html, /catalog.html)
  │    └─ [Save & Apply to Lobby] -> writes localStorage + updates RoomPreview state
  └─ Tab 2: Call History & Gemini QA Judge
       ├─ Fetches GET /api/v1/call-archives
       ├─ Displays CompletedCallBundle list + CallEvaluation scorecards (1–5 scores, Pass/Fail, findings, transcript)
       └─ [Run Gemini QA Judge] -> POST /api/v1/call-archives/{call_id}/evaluate
```

---

## Invariants

1. **Main screen stays free of developer toggle clutter** — Technical controls (`AssistViewSelector`, `seating`, `transport`, `composers`) live exclusively inside `BackplaneView`.
2. **Saving in Backplane updates `RoomPreview` immediately** — No full-page reload required; `RoomPreview` re-reads `surfaceFlags()` and `useAssistView()` when `BackplaneView` saves.
3. **Design-system compliance** — Uses shared token classes (`bg-card`, `bg-muted`, `text-foreground`, `text-muted-foreground`, `border`, `Button`, `Select`, `StatusChip`) with zero arbitrary Tailwind literals so `make check LANES=design` passes cleanly.

---

## Verification

| Req | Design mapping | Check |
|---|---|---|
| `63-customer-splash-and-backplane-toggle` | `RoomPreview.tsx` + `BackplaneView.tsx` surface configuration & save | `fnm exec --using $(cat .node-version) npm --prefix frontend test -- --run src/hosts/paired/RoomPreview.test.tsx` |
| `64-backplane-surface-config-and-qa-judge` | `BackplaneView.tsx` Call History & Gemini QA Judge tab | `fnm exec --using $(cat .node-version) npm --prefix frontend test -- --run src/hosts/paired/RoomPreview.test.tsx` |

Run before completion:

```bash
make check LANES=all
```

### Deviations

| Assumption or design point | What turned out true | What was done | Disposition |
|---|---|---|---|
