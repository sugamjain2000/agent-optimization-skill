# Remove custom shadow workflow state machine

**Status:** complete · **Owner:** Bobby · **From:** [roadmap entry](../roadmap/remove-shadow-workflow-engine.md) and [fix record](../fix/remove-shadow-workflow-engine.md)

---

## Definition of done

- **Kind of work:** Gateway middleware (`uim/`, `companion_tools/`, `kit/`), Replay compiler (`middleware/replay/`), client Kit (`middleware/client/`), Demo Cartridge fixtures (`demo-build/`), and authoring documentation (`docs/`).
- **Moves:** Retires rows `34-workflow-card-capture-reaches-gateway`, `37-workflow-steps-enforced`, and `48-native-workflow-actions-reach-gateway`, and delivers `58-remove-shadow-workflow-state-machine` in [requirements.md](../deliverable/requirements.md).
- **Checks:** `make check LANES=all` (`repo`, `gateway`, `companion-sync`, `replay`, `kit`, `frontend`, `distribution`). Runtime stage: local (`make check LANES=all`).
- **Proof types the rows may claim:** Code, Human.
- **Not verified here:** Downstream `aa-companion-voice-pilot` Cloud Run deployment (verified in its own repository first before this spec executes).
- **Verify scripts:** None (`verify/live_uim_workflow.py` is removed as part of this change).

---

## Summary

Remove the ~3,800 lines of custom shadow workflow state machine (`sops.json`, `start_workflow` / `advance_workflow` / `complete_workflow` tools, `uim/workflows.py` `workflowState` + `suggestedWorkflows` protobuf-JSON synthesis, `inject_active_workflow_guidances`, and `:analyzeContent` stepper button click interception in `uim/proxy.py`) from `agent-assist-demo-console`. Keep the real Companion platform surface: proactive `guidanceInstructions` cards (which carry numbered SOP checklists directly in markdown), real domain read/write tools and HITL `NEEDS_CONFIRMATION` gates, `KnowledgeAgent` grounding, reactive `:analyzeContent`, and the core `sanitize_companion_payload` hygiene for real tool calls and guidance cards.

**Why now:** Extensive live testing in `aa-companion-voice-pilot` demonstrated that maintaining a shadow workflow state machine in Python middleware to drive Google UIM's stepper is brittle and violates the reference-middleware ethos of exposing real Google Cloud platform contracts without shadow product extensions.

---

## Assumptions

1. **Downstream settles first** — `aa-companion-voice-pilot` completes its workflow removal first so any edge cases in UIM rendering or `companion.yaml` instruction structure are proven before mirroring here.
2. **Real UIM hygiene remains required** — Google UIM (`v1/companion_agent.js`) still requires `sanitize_companion_payload` to strip blank tool-only stub cards and populate `toolCall.displayName` / `answerRecord` on real OpenAPI tool calls (verified in `.adlc/findings.md` `UIM-69`, `UIM-70`, `UIM-80`).

---

## Requirements

- `58-remove-shadow-workflow-state-machine` — [requirements › Later](../deliverable/requirements.md#later)
- Supersedes `34-workflow-card-capture-reaches-gateway`, `37-workflow-steps-enforced`, and `48-native-workflow-actions-reach-gateway` — [requirements › Live workflow actions](../deliverable/requirements.md#live-workflow-actions)

### Not in this change

- **Domain OpenAPI tools and HITL gates** — `get_customer_context`, `get_wire_context`, `verify_member_identity`, `issue_replacement_card`, and `create_follow_up_case` are real domain tools and stay untouched.
- **Core UIM payload sanitization (`sanitize_companion_payload`)** — Blank stub card stripping and `toolCall.displayName` / `answerRecord` population stay intact.

---

## Architecture and data flow

### Files and modules to remove or trim (~3,800 lines)

| Surface | Path | Disposition |
|---|---|---|
| Gateway UIM workflow synthesizer | `middleware/gateway/src/companion_gateway/uim/workflows.py` (423 lines) | **Delete file** |
| Gateway UIM payload sanitizer | `middleware/gateway/src/companion_gateway/uim/sanitize.py` | **Trim ~140 lines** (`inject_active_workflow_guidances`, `DEFAULT_WORKFLOW_OPENER_TITLES`); retain `sanitize_companion_payload` |
| Gateway UIM proxy | `middleware/gateway/src/companion_gateway/uim/proxy.py` | **Trim ~90 lines** (`parse_native_workflow_action` short-circuit and `reemit_active_workflows` hooks) |
| Companion tools service, models, routes, repository | `middleware/gateway/src/companion_gateway/companion_tools/{service,models,routes,repository}.py` | **Trim ~1,100 lines** (`SopDefinition`, `WorkflowRun`, `start_workflow`, `advance_workflow`, `capture_step`, `complete_workflow`, `native_workflow_action`); retain domain tools |
| Replay workflow synthesizer | `middleware/replay/src/companion_replay/workflow.py` | **Delete or reduce to no-op compatibility** |
| Demo Cartridge SOP fixtures & toolsets | `demo-build/**/sops.json`, `demo-build/**/cymbal_health_workflows.json` | **Delete files** and remove workflow tool references from `companion-agent-v1.yaml` |
| Shadow workflow test suites | `middleware/gateway/tests/{test_uim_workflows,test_kit_workflow_capture,test_workflow_prod_coexistence}.py` | **Delete files** (~1,415 lines) |
| React `companion-kit` double reducer & `kit/provider.py` shredding | `middleware/gateway/src/companion_gateway/kit/provider.py`, `middleware/client/src/core/{canonical-reducer,reducer,guidance-feed}.ts` | **Simplify standalone (~600+ lines cut):** Keep `toolCalls` (`displayName` fallback from `action`/`tool`) and `citations` attached directly to each `guidance` in `kit/provider.py` as returned by the Dialogflow API; collapse `canonical-reducer.ts` + `reducer.ts` + `guidance-feed.ts` into one flat reducer with **zero imports or coupling to `uim/`** |

---

## Invariants

1. **Zero interdependence between `uim/` and vanilla React (`kit/` + `companion-kit`)** — The `uim/` package (`uim/sanitize.py`, `uim/proxy.py`, `uim/notifier.py`) and the vanilla React stack (`kit/provider.py`, `middleware/client/src/core/`, `AssistPanel`) must never import or depend on each other. Each reads the Dialogflow API contract cleanly on its own terms.
2. **No shadow `workflowState` injection** — Neither `uim/` nor `kit/` synthesizes or injects `workflowState` or `suggestedWorkflows`.
3. **High-fidelity React guidance cards with less LOC** — `kit/provider.py` preserves the Dialogflow API's native co-location of `toolCalls[]` (with human-readable `displayName`) and `citations[]` on each guidance item instead of shredding them into disconnected events, allowing `companion-kit` to drop its multi-pass reducer gymnastics.
4. **All 7 lanes pass** — `make check LANES=all` exits `0` after removal and simplification.

---

## Verification

| Req | Design mapping | Check |
|---|---|---|
| `58-remove-shadow-workflow-state-machine` | Removal of `uim/workflows.py`, `inject_active_workflow_guidances`, workflow tool routes, and `sops.json` | `make check LANES=all` |

Run before candidate review:

```bash
make check LANES=all
```

### Deviations

| Assumption or design point | What turned out true | What was done | Disposition |
|---|---|---|---|
