# Private GA CompanionAgentWorkflows delivery

**Status:** complete · **Owner:** Bobby · **From:** [UIM connector transport](../roadmap/ROADMAP.md)

---

## Definition of done

- **Kind of work:** Gateway UIM payload sanitizer & proxy (`middleware/gateway/src/companion_gateway/uim/{sanitize,proxy}.py`), deterministic `CueService` workflow wire emitter & interactive reducer (`middleware/gateway/src/companion_gateway/cues/{workflow_wire,service,routes}.py`), React Companion Kit event normalizer (`middleware/gateway/src/companion_gateway/provider_events/normalizer.py`), React `WorkflowCard` (`frontend/src/cockpit/assist/proactive/WorkflowCard.tsx`), and Cymbal workflow & cue linter (`repo-tooling/checks/lint_demo_build.py`)
- **Moves:** "Private GA `CompanionAgentWorkflows` End-to-End Delivery" in [deliverable/scope.md](../deliverable/scope.md#outcome)
- **Checks:** `make check LANES="repo gateway kit frontend"`. Runtime stage: local — boots by hand with `make dev`
- **Proof types the rows may claim:** Code
- **Not verified here:** Live Google Cloud project allowlist provisioning for a new customer project (external platform prerequisite documented in [findings.md](../findings.md))
- **Verify scripts:** `verify/replay_uim.py` (verifies `<companion-agent-active-workflow>` mounts inside the real UIM shadow DOM)

---

## Summary

Delivers end-to-end Private GA `CompanionAgentWorkflows` across both the Google UI Modules (`<agent-assist-companion-agent>`) renderer and the custom React Companion Kit (`WorkflowCard.tsx`), porting the already-hardened UIM relay and proxy logic from `gecx-demo-console` (`backend/conversations/uim_relay.py` and `backend/uim_connector/proxy_responses.py`). On the UIM path, `uim/sanitize.py` (`prepare_uim_relay_data`) normalizes `workflowState` and `suggestedWorkflows`, enforces the `xz() = tH() || Ll()` view-slot precedence rule by stripping top-level `suggestedAction` and `suggestedReply` when `wf_state.get("state") == "RUNNING"` or active steps exist, co-locates `suggestedWorkflows: [{"workflow": id, "displayName": title}]` so `<companion-agent-active-workflow>` mounts with its resolved workflow header title, scrubs leaked snake_case tool names (`_scrub_suggested_action`), sets `workflowState = {}` on tool-only pushes so UIM doesn't paint blank cards, and extracts `groundingMetadata.groundingChunks`. In parallel, `uim/proxy.py` ports `_normalize_reactive_analyze_request` (converting `{textInput: {companionQuery}}` into `{textInput: {text, languageCode: "en-US"}, assistQueryParams: {isReactiveQuery: True}}`), `_await_real_reactive_response`, and `_rewrite_lifecycle_state` (`COMPLETED` $\to$ `IN_PROGRESS`). On the React Companion Kit path, `provider_events/normalizer.py` and `WorkflowCard.tsx` normalize and render all 5 Private GA step types (`SYSTEM_ACTION`, `INFORMATION_COLLECTION`, `MANUAL_ACTION`, `INFORMATIONAL_MESSAGE`, `END_WORKFLOW`), surface `messageSuggestionConfig.verbatim: true` with a `Required` compliance badge, and preserve non-PII operational tool arguments (`order_id`, `tier`, `amount`, `status`, etc.).

**Why now:** Without `:publish` `{"markLive": true}`, `END_OF_UTTERANCE`, and UIM `tH() || Ll()` sanitization, Private GA workflows either fail to trigger at runtime or get masked inside the UIM web component by top-level action/reply slots.

---

## Assumptions

1. **UIM bundle view-slot precedence (`xz() = tH() || Ll()`)** — In the live `gstatic` UIM bundle (`v2/common/container.js`), `<companion-agent-guidance>` evaluates `tH()` (`suggestedAction` / `suggestedReply`) before `Ll()` (`<companion-agent-active-workflow>`). Stripping top-level `suggestedAction` and `suggestedReply` on active workflow guidance items is required for `Ll()` to mount (verified 2026-10-06 in `.adlc/findings.md`).
2. **UIM workflow title lookup (`item.suggestedWorkflows`)** — `<companion-agent-active-workflow>` resolves its header title by matching `workflowState.workflowDetails.workflowTitle` against `item.suggestedWorkflows` (`workflow` / `displayName`) on the same guidance item (verified 2026-10-06 in `.adlc/findings.md`).

---

## Requirements

- `72-uim-workflow-view-slot-precedence-and-title` — [requirements › Private GA CompanionAgentWorkflows delivery](../deliverable/requirements.md#private-ga-companionagentworkflows-delivery)
- `73-react-workflow-stepper-all-step-types-and-verbatim` — [requirements › Private GA CompanionAgentWorkflows delivery](../deliverable/requirements.md#private-ga-companionagentworkflows-delivery)
- `74-workflow-publish-mark-live-and-end-of-utterance` — [requirements › Private GA CompanionAgentWorkflows delivery](../deliverable/requirements.md#private-ga-companionagentworkflows-delivery)

### Not in this change

- **Custom gateway-owned shadow workflow state machines** — permanently retired by [remove-shadow-workflow-engine.md](remove-shadow-workflow-engine.md) (`58-remove-shadow-workflow-state-machine`); all workflow state comes from native Dialogflow `companionAgentWorkflows` wire events.

---

## Architecture and data flow

### Components

```text
Dialogflow AnalyzeContent / PubSub (companionSuggestion)
  ├──► uim/sanitize.py (sanitize_companion_payload)
  │      ├── detects active workflowState.workflowDetails.steps (IN_PROGRESS | COMPLETE)
  │      ├── strips top-level suggestedAction & suggestedReply so tH() is null and Ll() mounts
  │      └── injects suggestedWorkflows: [{"workflow": id, "displayName": title}] on the item
  │            └──► /ui-modules-socket ──► <companion-agent-active-workflow>
  │
  └──► provider_events/normalizer.py (_normalize_workflow_From_guidance)
         ├── extracts stepType (SYSTEM_ACTION | INFORMATION_COLLECTION | MANUAL_ACTION | INFORMATIONAL_MESSAGE | END_WORKFLOW)
         ├── extracts messageSuggestionConfig.verbatim (bool) + suggestedReplyText
         └── preserves operational CXAS tool parameters/results (masks only sensitive PII keys)
               └──► companion_event_v1 (workflow.updated) ──► frontend/src/cockpit/assist/proactive/WorkflowCard.tsx
```

### Schemas

#### Private GA `CompanionAgentWorkflow` Resource (`demo-build/brands/<brand>/workflows/*.json`)

```json
{
  "displayName": "Dispute Transaction",
  "workflowTriggerConfig": {
    "triggerInstruction": "Trigger when the customer wants to dispute an unauthorized or unrecognized charge.",
    "exampleQueries": [
      "I don't recognize this charge on my statement",
      "I need to dispute a transaction"
    ]
  },
  "steps": [
    {
      "name": "verify_identity",
      "stepType": "INFORMATION_COLLECTION",
      "instruction": "Confirm the transaction date, merchant name, and amount with the customer.",
      "exitCriteria": "The customer has confirmed the transaction details."
    },
    {
      "name": "lookup_transaction",
      "stepType": "SYSTEM_ACTION",
      "instruction": "Look up the disputed transaction in the core banking ledger.",
      "systemActionConfig": {
        "cesTool": "projects/{project}/locations/{loc}/apps/{app}/tools/lookup_transactions"
      }
    },
    {
      "name": "read_provisional_credit_disclosure",
      "stepType": "INFORMATIONAL_MESSAGE",
      "instruction": "Read the provisional credit disclosure verbatim to the customer.",
      "messageSuggestionConfig": {
        "suggestedMessage": "We will issue a provisional credit within 2 business days while we investigate your claim.",
        "verbatim": true
      }
    },
    {
      "name": "file_dispute_ticket",
      "stepType": "MANUAL_ACTION",
      "instruction": "Submit the dispute claim and provide the reference number to the customer."
    },
    {
      "name": "complete_dispute",
      "stepType": "END_WORKFLOW",
      "instruction": "Confirm if the customer has any other questions about their statement."
    }
  ]
}
```

#### Extended `WorkflowStepView` Contract (`middleware/gateway/src/companion_gateway/provider_events/` & `middleware/client/src/core/types.ts`)

```python
from typing import Literal
from pydantic import BaseModel

WorkflowStepType = Literal[
    "SYSTEM_ACTION",
    "INFORMATION_COLLECTION",
    "MANUAL_ACTION",
    "INFORMATIONAL_MESSAGE",
    "END_WORKFLOW",
    "STEP_TYPE_UNSPECIFIED",
]

class WorkflowStepView(BaseModel):
    step_id: str
    title: str
    description: str | None = None
    status: Literal["pending", "in_progress", "completed", "failed", "skipped"]
    step_type: WorkflowStepType = "STEP_TYPE_UNSPECIFIED"
    suggested_reply: str | None = None
    verbatim: bool = False
    tool_execution_id: str | None = None
```

### UIM Sanitizer Rules (`middleware/gateway/src/companion_gateway/uim/sanitize.py`)

When `sanitize_companion_payload(payload)` inspects each item in `guidances`:
1. If `item.get("workflowState", {}).get("workflowDetails", {}).get("steps")` contains any step with `stepProgressState in ("IN_PROGRESS", "COMPLETE")`:
   - Remove top-level `item["suggestedAction"]` and `item["suggestedReply"]` (any nested `step["suggestedAction"]` and `step["suggestedReply"]` inside `workflowDetails.steps` are preserved so the active workflow stepper renders its step-level action cards and reply pills).
   - Ensure `item["suggestedWorkflows"]` contains `{"workflow": workflow_id, "displayName": workflow_title}` (where `workflow_title` is derived from `workflowDetails.workflowTitle` or human-cased from the resource slug) so `<companion-agent-active-workflow>` renders its header title.

### Deterministic `CueService` workflow wire emission and build linter (`AADC-001`)

Deterministic live cues (`companion_gateway/cues/`) emit the same protobuf-clean `CompanionAgentWorkflow` wire contract on `UimNotifier` as live Dialogflow sessions while preserving YAML regex state-machine triggers (`when.any_of`, `speaker`, `fire_once`, `after_rule_id`, and multi-event `emit`):

- **Protobuf-clean step oneofs:** `cues/workflow_wire.py` emits `systemAction.cesToolSpec` (omitting `messageSuggestionConfig`), `endWorkflowStep` without `actions`, and `informationCollectionAction` variables with `stringType: {}`.
- **Two-entry `COMPLETED` split and tool-only suppression:** Completed workflows split into `[wf_guidance, closing_guidance]` so `<companion-agent-active-workflow>` settles cleanly while the closing `suggestedReply` chip stays clickable; tool-only completion cues emit `guidances: []` with `workflowState: {}`.
- **Interactive step reduction and cross-cue persistence:** `POST /api/v1/cues/workflow-action` and `POST /api/v1/cues/analyze-content` advance, skip, revert, edit `stepVariables`, or exit active workflows, carry `RUNNING` workflows across non-gate coaching cues, and confirm `/answerRecords/local-tool-*` HITL cards.
- **Offline workflow and cue linter (`repo-tooling/checks/lint_demo_build.py`):** Validates sequential and graph-branched `CompanionAgentWorkflow` specs, contiguous step progression, `effective_cue_replies` (`verbatim` boolean guard), and live-cue dual-stream suppression (`LINT-E003..E008`, `LINT-W003..W016`).

### Streaming-first delivery alignment (`AADC-005`)

Reactive Companion queries and in-band `BidiStreamingAnalyzeContent` proactive updates relay directly to `UimNotifier` and `companion_event_v1` without waiting for Cloud Pub/Sub; full Pub/Sub retirement once unary UIM tool confirmations stream in-band is tracked in `AADC-005`.

---

## Invariants

1. **Zero `uim` imports in `provider_events/normalizer.py`** — The React normalizer and UIM sanitizer remain completely decoupled (`check-repository.sh` enforces this boundary).
2. **Only sensitive PII keys are masked in tool parameters** — `provider_events/normalizer.py` masks explicit PII keys (`ssn`, `tax_id`, `dob`, `date_of_birth`, `card_number`, `cvv`, `pin`, `password`, `secret`) while keeping operational Cymbal tool arguments (`order_id`, `account_id`, `transaction_id`, `tier`, `amount`, `plan_id`, `imei`, `status`) visible in `WorkflowCard` and `ProactiveGuidanceCard`.
3. **Every workflow definition satisfies Private GA `:publish` & `END_OF_UTTERANCE` contracts** — Workflow definitions include `workflowTriggerConfig` (`triggerInstruction` + `exampleQueries`), valid step oneof configurations, and `companionAgents` binds `skillTriggeringEvent: "END_OF_UTTERANCE"` (published live via `companion-sdk` `:publish` `{"markLive": true}`).

---

## Verification

| Req | Design mapping | Check |
|---|---|---|
| `72-uim-workflow-view-slot-precedence-and-title` | `middleware/gateway/src/companion_gateway/uim/sanitize.py` | `uv run --directory middleware/gateway pytest tests/test_uim_sanitize.py` |
| `73-react-workflow-stepper-all-step-types-and-verbatim` | `middleware/gateway/src/companion_gateway/provider_events/normalizer.py`, `frontend/src/cockpit/assist/proactive/WorkflowCard.tsx` | `uv run --directory middleware/gateway pytest tests/test_provider_event_normalizer_coalesce.py` and `npm --prefix frontend test -- src/cockpit/assist/` |
| `74-workflow-publish-mark-live-and-end-of-utterance` | `demo-build/brands/*/workflows/*.json` | `uv run --directory middleware/gateway pytest tests/test_cymbal_seeds.py` |

Run before candidate review:

```bash
make check LANES="repo gateway kit frontend"
```

### Deviations

| Assumption or design point | What turned out true | What was done | Disposition |
|---|---|---|---|
