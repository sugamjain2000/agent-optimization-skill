# Workflow State Lifecycle & UIM Synchronization

This document covers how Standard Operating Procedure (SOP) workflows execute in the gateway, how human and native stepper interactions reach the state machine, why CES model-driven workflow tool calls do not automatically update Google UI Modules (`<agent-assist-companion-agent>`), and how nonce-less Socket.IO pushes resync the module stepper.

---

## 1. Gateway Authority & State Machine Rules

`workflowState` is not a native Google backend wire surface ([UIM-14](../qa-log.md#L69), [REQ-E1](../../../middleware/replay/recording-shapes/sources/contracts/tool-contract.md#L430)). Dialogflow never originates workflow state transitions on its own. Instead, the gateway owns the state machine (`companion_tools/service.py` and `repository.py::commit_workflow`) backed by checked-in SOP definitions (`sop_definitions.json`).

### Model-Driven Tool Routes (`/api/v1/companion-tools/*`)
CES sandbox and OpenAPI tools drive workflows by calling OIDC-verified routes on `companion_tools/routes.py`:
- `POST /api/v1/companion-tools/start-workflow`
- `POST /api/v1/companion-tools/advance-workflow`
- `POST /api/v1/companion-tools/capture-workflow`
- `POST /api/v1/companion-tools/complete-workflow`

Each transition commits atomically to one run record per `(call, workflow_ref)` and appends a canonical `workflow.update` event (`visible_to: ["agent"]`) through `CommittedEventPublisher` ([REQ-E2-r](../../../middleware/replay/recording-shapes/sources/contracts/gateway-workflow.md#L211-L233)). The HTTP response returns a self-educating thin acknowledgement containing `active_step_ref` and `active_step_required_variables`, instructing the model on what variables to collect next.

### State Transition Invariants ([live-workflow-actions.md](../../../.adlc/spec/live-workflow-actions.md#L44-L46))
1. **Active-Step Enforcement (`37-workflow-steps-enforced`)**:
   - Captures and completions are accepted only for the currently active step. Attempting to skip ahead to a later step is refused with state unchanged (`test_skipping_ahead_to_a_later_step_is_refused_and_state_is_unchanged`).
   - Marking a step done without its required variables is blocked visibly (`test_marking_a_step_done_without_its_required_value_is_blocked_visibly`).
2. **Partial Variable Capture**:
   - Submitting a subset of required variables persists those values on the active step without completing it (`test_variable_edit_persists_on_the_active_step_without_completing_it`).
3. **Retry Idempotency vs. Conflict**:
   - An exact retry of `advance-workflow` for an already completed step returns `200` without re-emitting duplicate events (`test_advance_workflow_retry_for_the_same_step_does_not_re_emit`).
   - A retry that attempts to change captured values on a finished step is refused with `409 WORKFLOW_STEP_ALREADY_DONE`.
4. **Early Exit / Completion**:
   - Exiting or completing early records terminal status (`MANUALLY_EXITED` / `COMPLETED`) without fabricating completion on unfinished downstream steps. Going back to an earlier step clears downstream completion while retaining captured values for review.

---

## 2. Human & Native Stepper Request Routing

Both UI renderers drive the exact same `CompanionToolService` state machine through surface-specific ingress paths ([live-workflow-actions.md](../../../.adlc/spec/live-workflow-actions.md#L31-L32)):

```text
React Cockpit (gecx:companion-ui=react)
  └─> POST /api/demo/presenter/kit/workflow-capture (or paired route)
        └─> CompanionToolService.capture_step / advance_workflow
              └─> Appends workflow.update ──> SSE Stream ──> Kit Reducer

Google UIM Stepper (gecx:companion-ui=uim)
  └─> POST /api/v1/uim/df/v2beta1/.../participants:analyzeContent
        └─> uim/proxy.py :: _workflow_reply (local intercept, never forwarded upstream)
              └─> uim/workflows.py :: parse action ──> CompanionToolService.native_workflow_action
                    └─> Returns full xN snapshot (to_native_workflow_state) inline + appends workflow.update
```

### Native UIM Request Shapes ([workflows.md](../google-ui-modules/workflows.md#L38-L45))
When an agent interacts with `<agent-assist-companion-agent>`, the widget dispatches `analyze-content-requested` containing `companionSuggestionInput.workflowState` in one of four canonical shapes:

| Agent Action | Native `workflowState` Sent by Widget | Gateway Handling (`uim/workflows.py`) |
|---|---|---|
| **Launch workflow** | `{workflowDetails: {workflow: id}, state: "RUNNING"}` | Starts or switches active run; returns full `RUNNING` snapshot. |
| **Exit workflow** | `{workflowDetails: {workflow: id}, state: "MANUALLY_EXITED"}` | Marks run exited; returns terminal snapshot (moves stepper to history). |
| **Mark step done / Go back** | `{workflowDetails: {workflow: id}, steps: [{details: {id: stepId}, state: "DONE" \| "ACTIVE"}]}` | Validates required variables on `DONE` or rewinds active index on `ACTIVE`. |
| **Edit step variable** | `{workflowDetails: {workflow: id}, stepVariables: [{stepId, variables: [{variable: {name}, value}]}]}` | Persists variable value on step; updates `Mark done` button enablement (`aT()`). |

`uim/proxy.py::_workflow_reply` intercepts every `:analyzeContent` body carrying `workflowState` and answers locally using `to_native_workflow_state()`, which projects the complete `xN` snapshot rather than a diff ([48-native-workflow-actions-reach-gateway](../../../.adlc/spec/live-workflow-actions.md#L46)). Browser-authored provider JSON never leaves the gateway.

---

## 3. The Verified Live UIM Gap (`verify/live_uim_workflow.py`)

While human clicks inside the native UIM stepper round-trip through `uim/proxy.py` and receive an immediate inline `:analyzeContent` response, **model-driven tool calls (`start-workflow`, `advance-workflow`) leave the mounted UIM module blank or stale**.

### Root Cause
1. Model tool calls hit `/api/v1/companion-tools/{start,advance}-workflow`, which commit the run and publish `workflow.update` to the typed `companion_event_v1` log.
2. `workflow.update` is a canonical Kit event, not a provider Pub/Sub event. It never enters `provider_events/application.py::_UIM_DATA_TYPES`.
3. Consequently, `uim/notifier.py` emits zero Socket.IO frames to the conversation room, and the UIM module never learns that a workflow started or advanced ([.adlc/findings.md 2026-09-19](../../../.adlc/findings.md#L47-L51)).

### REST Bootstrap Precondition ([.adlc/findings.md 2026-09-19](../../../.adlc/findings.md#L47-L51))
Before any Socket.IO push can render in `<agent-assist-companion-agent>`, the module must complete its REST bootstrap sequence through `/api/v1/uim/df/v2beta1/...`:
1. `GET conversations/<id>`
2. `GET conversations/<id>/participants`
3. `GET conversationProfiles/<id>`
4. `PATCH conversations/<id>/participants/agent?updateMask=agentDesktopSource`
5. Socket.IO emit: `join-conversation` (room name `<project>/conversations/<id>`) and receipt of lifecycle `CONVERSATION_STARTED`.

Any Socket.IO frame pushed before the client joins the room is dropped silently by `uim/notifier.py` (`notifier._joins`).

### Hermetic Browser Proof ([verify/live_uim_workflow.py](../../../verify/live_uim_workflow.py))
`uv run verify/live_uim_workflow.py` boots the hermetic console with the real gstatic `companion_agent.js` bundle in Playwright Chromium and drives the exact CES tool loop:

| Experiment Step | Gateway / Tool Action | Observed UIM DOM & Bus Result |
|---|---|---|
| **Act 1: Tool Start** | `POST /api/v1/companion-tools/start-workflow` (`workflow_ref="card-decline"`) $\rightarrow$ `200 OK` (`active_step_ref="ws_1"`). | **Zero workflow DOM nodes** (`card_count == 0`). Typed stream updated; UIM room received zero frames. **Gap confirmed.** |
| **Act 2: Suggestion Push & Launch** | Push lifecycle `CONVERSATION_STARTED` + provider-shaped `suggestedWorkflows` frame to Socket.IO room, then click card. | `companion-agent-suggested-workflow` card renders. Clicking Launch round-trips through `uim/proxy.py` and mounts `companion-agent-workflow-stepper` at step `ws_1`. |
| **Act 3: Tool Advance** | `POST /api/v1/companion-tools/advance-workflow` (`completed_step_ref="ws_1"`, `captured_variables={"purchase_amount": "112.00"}`) $\rightarrow$ `200 OK` (run at `ws_2`). | **Stepper remains frozen on `ws_1`** (`ws_2` variable label `claim_number` count = `0`). **Gap confirmed.** |
| **Act 4: Nonce-Less State Push** | Push provider-shaped `suggestion` envelope carrying updated `workflowState` (`active_index=1`) **without a `nonce`** over Socket.IO. | Stepper **resyncs immediately to `ws_2`** (`claim_number` nodes > `0`). |

---

## 4. The Nonce-Less Resync Seam & Synthesis Bridge

### How the UIM Journal (`bX()`) Processes Pushes ([workflows.md](../google-ui-modules/workflows.md#L138-L148))
The UIM module's internal journal (`bX()` in `companion_agent.js`) correlates `analyze-content-response-received` frames by `payload.nonce`:
- **Matching Nonce**: Updates the pending `loadingState: "LOADING"` journal entry to `"LOADED"`.
- **Unmatched Nonce**: Dropped silently.
- **Omitted Nonce (`!nonce` branch)**: When `payload.nonce` is absent, `bX()` appends a **brand-new completed journal entry**. The module's client-side selectors (`Ll()` for active `RUNNING` workflow, `QU()` for suggested banners, `bT()` for terminal history deduplicated by `workflow + "|" + executionId`) immediately re-evaluate against the new entry and resync the DOM.

### Internal-Delivery Synthesis Bridge Architecture
To close the model-driven relay gap without bypassing the durable event log or introducing a separate Socket.IO side channel, workflow commits bridge into the existing provider ingestion pipeline (modeled on `provider_events/application.py::ingest_bidi`):

1. **Project Native Snapshot**:
   - Whenever `commit_workflow` commits a transition, project the full `workflowState` snapshot using `uim/workflows.py::to_native_workflow_state()`.
   - On initial run start (`start-workflow`), include the `suggestedWorkflows` entry in the same guidance so the module's card-to-stepper journal history is complete.
2. **Wrap in Accepted Provider Envelope**:
   - Embed the projection at `suggestionResults[0].generateCompanionSuggestionsResponse.companionSuggestion.guidances[].workflowState`, adhering to the normalizer's allow-listed top-level keys (`normalizer.py::_SUGGESTION_TOP_LEVEL_KEYS`, `_RESULT_KEYS`, `_GENERATED_KEYS`).
3. **Commit via Internal Delivery (`ingest_bidi` pattern)**:
   - Pass the synthesized envelope through an internal delivery entry point on `ProviderEventApplication` (no external Pub/Sub push auth required).
   - Set `executionId` to the run's durable identity (`workflow|executionId` dedup key) and **omit `nonce`**.
   - Commit the event durably as kind `suggestion`.
4. **Automatic Room Relay**:
   - The existing `_UIM_DATA_TYPES` tail on `ProviderEventApplication` relays the committed frame verbatim to `uim/notifier.py`.
   - Because the synthesized frame lands in the durable event log, live Socket.IO rooms and Replay evidence share one source of truth.

### Rejected Alternatives
- **Extending `_UIM_DATA_TYPES` to watch `workflow.update`**: Wrong architectural layer; `_UIM_DATA_TYPES` filters provider-ingested Pub/Sub envelopes, whereas `workflow.update` is a downstream kit event.
- **Calling `notifier.relay` directly from `CompanionToolService`**: Skips the durable log, splits the emit path, and prevents Replay recordings from reconstructing the UIM room state.
- **Forwarding native UIM workflow requests upstream to Dialogflow**: Upstream has no native workflow state machine (`UIM-14`); the local proxy intercept remains the sole authority.
