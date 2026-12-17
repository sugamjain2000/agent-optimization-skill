# Simplify React Companion Kit and Dialogflow normalizer

**Status:** complete · **Owner:** Bobby · **From:** [roadmap entry](../roadmap/simplify-react-companion-kit.md)

---

## Definition of done

- **Kind of work:** Gateway event normalizer (`middleware/gateway/src/companion_gateway/provider_events/normalizer.py`), client SDK core (`middleware/client/src/core/`), and React assistance cards (`frontend/src/cockpit/assist/`). Leaves `uim/` and `LiveAssistPanel.tsx` (`"uim" | "react"` seam) untouched.
- **Moves:** Delivers `59-react-normalizer-preserves-guidance-unit` and `60-react-kit-single-reducer-zero-uim-coupling` in [requirements.md](../deliverable/requirements.md).
- **Checks:** `make check LANES=all` (`repo`, `gateway`, `companion-sync`, `replay`, `kit`, `frontend`, `distribution`). Runtime stage: local (`make check LANES=all`).
- **Proof types the rows may claim:** Code.
- **Not verified here:** Google UI Modules (`uim/`) behavior, which remains independent.
- **Verify scripts:** None.

---

## Summary

Simplify the vanilla React assistance pipeline (`provider_events/normalizer.py` $\rightarrow$ `companion-kit` $\rightarrow$ `<AssistPanel />`) so it reads Dialogflow's `companionSuggestion.guidances[]` contract directly without shredding each card into disconnected synthetic events and re-reducing them through multiple stacked TypeScript reducers. Preserve co-located `toolCalls[]` (with human-readable `displayName` fallback from `action`/`tool`) and `citations[]` directly on each `GuidanceItem`, filter blank tool-only stub cards once in `provider_events/normalizer.py`, and collapse `canonical-reducer.ts`, `reducer.ts`, and `guidance-feed.ts` into a single flat reducer — **with zero imports or coupling between `uim/` and the React stack**.

**Why now:** We want to keep the React renderer behind `LiveAssistPanel.tsx` as a high-fidelity alternative when new Dialogflow capabilities are not yet supported by Google's UIM bundle, without carrying 5,700+ lines of over-engineered event shredding and double reduction.

---

## Assumptions

1. **Executes after or alongside `remove-shadow-workflow-engine`** — Retiring `WorkflowStateEventPayload` and `workflow.*` envelopes removes ~30% of `normalizer.py` and `canonical-reducer.ts` before reducer consolidation begins.
2. **Dialogflow `guidances[]` is the natural card boundary** — Every proactive card in `generateCompanionSuggestionsResponse.companionSuggestion.guidances[]` already groups its `displayTitle`, `suggestedAction`, `suggestedReply`, `citations[]`, and `toolCalls[]` on one object in the provider payload.

---

## Requirements

- `59-react-normalizer-preserves-guidance-unit` — [requirements › Later](../deliverable/requirements.md#later)
- `60-react-kit-single-reducer-zero-uim-coupling` — [requirements › Later](../deliverable/requirements.md#later)

### Not in this change

- **Sharing code with `uim/sanitize.py`** — Explicitly rejected. `uim/` and the vanilla React stack (`provider_events/` + `middleware/client/src/core/`) remain 100% independent so UIM-specific Angular workarounds never leak into the React SDK.

---

## Architecture and data flow

### Components

```text
Dialogflow Pub/Sub / REST payload
   │
   ▼
provider_events/normalizer.py  (standalone, zero imports from uim/)
   ├─ Drops blank tool-only stub guidances & attaches completed read tools to surviving guidance card
   ├─ Normalizes tool displayName (displayName || toolDisplayName || action || tool)
   └─ Emits cohesive ProactiveGuidanceEventPayload (carrying its own citations[] + toolExecutions[])
   │
   ▼
middleware/client/src/core/reducer.ts  (single flat reducer; canonical-reducer.ts + guidance-feed.ts merged)
   │
   ▼
frontend/src/cockpit/assist/AssistPanel.tsx  (renders GuidanceCard with inline citations & grounding tool chips)
```

### Target LOC Reduction & Fidelity Upgrades

| File | Current Lines | Target Change |
|---|---|---|
| `middleware/gateway/src/companion_gateway/provider_events/normalizer.py` | 1,677 lines | Remove `WorkflowStateEventPayload` synthesis; filter blank tool-only stub cards once at normalization time; attach `toolExecutions[]` (`displayName`, `state`) directly onto `ProactiveGuidanceEventPayload` (**~450 lines cut**). |
| `middleware/client/src/core/canonical-reducer.ts` + `reducer.ts` + `guidance-feed.ts` | 857 lines (3 files) | Collapse into a single flat `reducer.ts` (~220 lines) that stores `GuidanceItem` entries directly without client-side stub filtering or multi-pass deduplication (**~630 lines cut**). |
| `middleware/client/src/core/recording-schema.ts` | 1,879 lines | Remove shadow `workflow.*` schema branches and dead legacy unions (**~400 lines cut**). |
| `frontend/src/cockpit/assist/proactive/` | React cards | Render co-located `guidance.toolExecutions` chips and inline citation footnotes directly on `GuidanceCard` for visual parity with UIM. |

---

## Invariants

1. **Zero coupling between `uim/` and React (`provider_events/` + `companion-kit`)** — No module in `provider_events/`, `kit/`, `middleware/client/src/core/`, or `frontend/src/cockpit/assist/proactive/` may import from `uim/`.
2. **`LiveAssistPanel.tsx` seam remains intact** — Switching `gecx:companion-ui` between `"uim"` and `"react"` mounts one surface exclusively with zero double-rendering.
3. **Co-located tool provenance on React `GuidanceCard`** — A guidance card grounded by `get_member_context` or a policy search carries those completed `ToolExecutionRecord` entries directly on `GuidanceItem.toolExecutions`.

---

## Verification

| Req | Design mapping | Check |
|---|---|---|
| `59-react-normalizer-preserves-guidance-unit` | `provider_events/normalizer.py` & `GuidanceItem` co-located `toolExecutions` + blank stub filtering | `cd middleware/gateway && uv run --frozen pytest -q tests/test_provider_event_normalizer.py` |
| `60-react-kit-single-reducer-zero-uim-coupling` | Single-pass `middleware/client/src/core/reducer.ts` + zero `uim/` imports | `make check LANES=all` |

Run before candidate review:

```bash
make check LANES=all
```

### Deviations

| Assumption or design point | What turned out true | What was done | Disposition |
|---|---|---|---|
