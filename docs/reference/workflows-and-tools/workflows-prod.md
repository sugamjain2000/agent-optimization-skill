# Production Companion Workflows (`google3` Ground Truth & Comparison)

This document captures how Google's production Companion Agent workflow engine works inside `google3` (`dialogflow.v2beta1.CompanionAgentWorkflow`, `agentis::companion_agent::WorkflowAgent`, and `GenerateCompanionSuggestionsHandler`) and compares it directly against the demo console's local gateway implementation (`CompanionToolService` + `uim/proxy.py`).

---

## Part 1: Standalone Production Architecture (How Google Companion Workflows Work)

### 1. Design-Time Resource Model (`CompanionAgentWorkflow` & `CompanionAgentWorkflowSpec`)

In production Dialogflow (`google/cloud/dialogflow/v2beta1/companion_agent_workflow.proto`), workflows are first-class, versioned Cloud resources managed by the `CompanionAgentWorkflows` service:

- **Resource URI**: `projects/{project}/locations/{location}/companionAgentWorkflows/{companion_agent_workflow}`
- **Versioning**: Mutable draft workflows are published into immutable snapshots via `PublishCompanionAgentWorkflow` (`projects/.../companionAgentWorkflows/{id}/versions/{version}`).
- **Graph Topology**: Unlike a simple linear list, a `CompanionAgentWorkflow` defines:
  - `root_step_id`: The starting step ID.
  - `repeated CompanionAgentWorkflowStep steps`: An unordered set of steps whose execution order is governed by `repeated CompanionAgentWorkflowStepTransition transitions` on each step.
  - **Conditional Branching**: Each transition targets a `target_step_id` gated by a `Condition` (e.g., `variable_condition: "customer_subscription_type == PREMIUM"`).
- **Step Types (`CompanionAgentWorkflowStep.Type`)**:
  1. `INFORMATIONAL_MESSAGE` (`1`): Guides the human agent to say or send a message (`InformationalMessageAction` with optional `MessageSuggestionConfig` verbatim/generative prompt).
  2. `INFORMATION_COLLECTION` (`2`): Prompts the human agent to collect structured variables from the customer (`InformationCollectionAction` with `repeated Variable variables`).
  3. `MANUAL_ACTION` (`3`): Directs the human agent to perform an action in an external system and acknowledge completion (`ManualAction` with optional output variables).
  4. `SYSTEM_ACTION` (`4`): Executed autonomously by the Companion Agent (`SystemAction` referencing a `CesToolSpec` or `ToolsetTool`, with optional human confirmation and `repeated OutputVariableMapping output_variable_mappings` that extract JSON field paths like `response.customers[0].name` into workflow variables).
  5. `END_WORKFLOW` (`5`): Terminal step with no actions or outgoing transitions.
- **Attachment to Companion Agent (`companion_agent.proto`)**:
  - A `CompanionAgent` resource binds up to 20 workflows via `repeated CompanionAgentWorkflowSpec companion_agent_workflow_specs = 11`.
  - Each spec configures `workflow` (resource URI), `proactive_enabled` (auto-suggested during conversation), and `reactive_enabled`.
  - Validator rule (`companion_agent_workflow_specs_validator.cc`): Any `CompanionAgent` with `companion_agent_workflow_specs` must configure its guidance skill with `skill_triggering_event = END_OF_UTTERANCE`.

---

### 2. Runtime Execution Loop (Router $\rightarrow$ LLM Delta $\rightarrow$ Server Accumulator $\rightarrow$ Full Snapshot)

```
Customer / Agent Turn (AnalyzeContent)
  │
  ▼
GenerateCompanionSuggestionsHandler (assist/service/generate_companion_suggestions_handler.cc)
  │
  ├─► Router Agent evaluates conversation context against attached CompanionAgentWorkflowSpecs
  │     └── Emits suggested_workflows (WorkflowDetails) or selects active workflow
  │
  ├─► WorkflowAgent (agentis/companion_agent/agents/guidance_agent/workflow_agent.cc)
  │     ├── Determines 1-based integer execution_id (GetCurrentWorkflowExecutionIdFromConversationState)
  │     └── LLM produces incremental model delta: WorkflowExecutionAgentModelOutputV1
  │           • current_step (active step ID)
  │           • completed_steps (newly completed step IDs this turn)
  │           • step_variables (newly extracted or updated variables)
  │
  ├─► Server-Side Accumulator (workflow_state_accumulator.h::AccumulateWorkflowExecutionState)
  │     ├── Merges previous turn's authoritative Guidance::WorkflowState with LLM delta
  │     ├── Automatically promotes previous ACTIVE step to DONE when current_step advances
  │     ├── Handles rollback: if current_step revisited an earlier step, truncates subsequent
  │     │   completed steps and prunes their variables (reverted_step_ids)
  │     └── Preserves eagerly collected variables for future/unvisited steps
  │
  ├─► Definition Hydration (common_util.cc::HydrateWorkflowStateFromDefinition)
  │     ├── Fetches active CompanionAgentWorkflow definition from service/memcache
  │     ├── Populates full step catalog (titles, subtitles, markdown instructions, actions)
  │     └── Correlates executed tool calls to step IDs via FIFO queues (BuildToolToStepQueues)
  │
  ▼
Wire Delivery (Pub/Sub ConversationEvent -> GenerateCompanionSuggestionsResponse)
  └── companion_suggestion.guidances[].workflow_state (FULL Guidance::WorkflowState snapshot)
```

#### Critical Wire Contract Facts:
1. **LLM Emits Deltas, Backend Emits Full Snapshots**: While the internal `WorkflowAgent` LLM outputs incremental turn deltas (`WorkflowExecutionAgentModelOutputV1`), `AccumulateWorkflowExecutionState` + `HydrateWorkflowStateFromDefinition` assemble a **complete, self-contained `Guidance::WorkflowState` snapshot** on every turn.
2. **Delivery Topic**: The hydrated `workflow_state` is delivered inside `GenerateCompanionSuggestionsResponse.companion_suggestion.guidances[].workflow_state` over the **existing suggestions Pub/Sub notification feed** (`new-suggestion-event`), not a separate workflow topic.
3. **1-Based Integer `execution_id`**: Production `Guidance::WorkflowState.execution_id` (`int32`) uniquely identifies each workflow run within a conversation (`common_util.h:196-203`). Starting a workflow assigns `max_execution_id + 1`; if an incomplete (`RUNNING`) instance of the same workflow exists in conversation history, its `execution_id` is resumed.

---

### 3. Human Override & Stepper Interaction Loop (`AnalyzeContentRequest`)

When a human agent interacts with the workflow stepper UI in `@google/ccaip- companion-agent` (the Angular UIM widget), `workflow_store.ts` dispatches an `AnalyzeContentRequest` with `companion_suggestion_input.workflow_state` populated:

- **Start Workflow**: `WorkflowState { workflowDetails: { workflow }, state: 'RUNNING' }` (`steps` and `stepVariables` empty)
- **Exit Workflow**: `WorkflowState { workflowDetails: { workflow }, state: 'MANUALLY_EXITED' }` (`steps` and `stepVariables` empty)
- **Complete Step**: `WorkflowState { workflowDetails: { workflow }, steps: [{ details: { id: stepId }, state: 'DONE' }] }`
- **Revert Step ("Go Back")**: `WorkflowState { workflowDetails: { workflow }, steps: [{ details: { id: stepId }, state: 'ACTIVE' | 'NOT_STARTED' }] }`
- **Edit Step Variable**: `WorkflowState { workflowDetails: { workflow }, stepVariables: [{ stepId, variables: [{ variable: { name }, value }] }] }`

#### How Upstream Handles Human Overrides (`companion_agent_utils.cc:816-920`)

In `GenerateCompanionSuggestionsHandler::ProcessAnalyzeContentRequest` (`generate_companion_suggestions_handler.cc:1482-1491`), when `request()->companion_suggestion_input().has_workflow_state()` is true:

1. `ConvertHumanWorkflowOverrideToEventProto` inspects the incoming `workflow_state` payload and translates it into an internal `agentis::EventProto` (`role = USER`, `mode = REALTIME`) containing structured JSON control events:
   - Step marked `DONE` $\rightarrow$ `{"type": "human_step_complete", "step_id": "<id>", "workflow": "<uri>"}`
   - Step marked `ACTIVE` or `NOT_STARTED` $\rightarrow$ `{"type": "human_step_revert", "step_id": "<id>", "workflow": "<uri>"}`
   - Variable modified in `step_variables` $\rightarrow$ `{"type": "human_variable_edit", "step_id": "<id>", "workflow": "<uri>", "changed_variables": [{"name": "...", "value": "..."}]}`
   - Top-level state override (`steps` and `step_variables` empty) $\rightarrow$ `{"type": "human_override", "state": "RUNNING" | "MANUALLY_EXITED", "workflow": "<uri>"}`
2. This control event is injected directly into the Agentis session state and triggers an immediate `GenerateCompanionSuggestions` evaluation.
3. The resulting updated full `Guidance::WorkflowState` snapshot is pushed back to the client on the Pub/Sub suggestion stream.
4. Meanwhile, the synchronous `AnalyzeContentResponse` returns to the UIM HTTP caller, clearing the `workflowStartCall` / `workflowEndCall` / `workflowStepUpdateCall` loading spinners in `workflow_store.ts`.

---

## Part 2: Comparison Matrix (`google3` Production vs. Demo Console Design)

| Dimension | `google3` Production Engine | Demo Console Gateway (`CompanionToolService` + `uim/proxy.py`) | Match Assessment |
| :--- | :--- | :--- | :--- |
| **SOP Storage & Schema** | `CompanionAgentWorkflow` proto resource with conditional graph transitions (`CompanionAgentWorkflowStepTransition`) and 5 typed step actions (`INFORMATIONAL_MESSAGE`, `INFORMATION_COLLECTION`, `MANUAL_ACTION`, `SYSTEM_ACTION`, `END_WORKFLOW`). | Static JSON (`sop_definitions.json`) with ordered linear `steps[]` (`id`, `title`, `instruction`, `required_entities`). Projected as `INFORMATION_COLLECTION` when `required_entities` exist, else `INFORMATIONAL_MESSAGE`. | **Wire-compatible subset**. Linear steps with markdown instructions and variables render identically in UIM. |
| **Execution Trigger & State Driver** | Server-side `WorkflowAgent` evaluates conversation turns automatically on `END_OF_UTTERANCE`, outputting model deltas (`WorkflowExecutionAgentModelOutputV1`). | Driven explicitly by CES/LLM tool callbacks (`POST /companion/tools/start-workflow`, `advance-workflow`, `complete-workflow`) hitting our gateway. | **Different driver, identical output**. Gateway acts as a deterministic stand-in for `WorkflowAgent`. |
| **Snapshot vs. Delta on Wire** | LLM emits deltas internally; server (`AccumulateWorkflowExecutionState` + `HydrateWorkflowStateFromDefinition`) emits **full `Guidance::WorkflowState` snapshots** on Pub/Sub. | `to_native_workflow_state()` builds and emits a **full `Guidance::WorkflowState` snapshot** on every transition. | **Exact 1:1 match**. Our projection matches Google's hydrated wire output. |
| **Delivery Channel** | Delivered inside `generateCompanionSuggestionsResponse.companion_suggestion.guidances[].workflow_state` on the existing suggestions Pub/Sub stream (`new-suggestion-event`). | Synthesized into `generateCompanionSuggestionsResponse.companionSuggestion.guidances[].workflowState` and pushed on `new-suggestion-event` via `ConnectorRegistry.emit_to_conversation()`. | **Exact 1:1 match**. UIM receives the exact envelope shape on the exact socket event it expects. |
| **Human Stepper Actions (`AnalyzeContent`)** | Upstream Dialogflow natively parses `AnalyzeContentRequest.companion_suggestion_input.workflow_state` via `ConvertHumanWorkflowOverrideToEventProto` (`human_step_complete`, `human_step_revert`, `human_variable_edit`, `human_override`). | `uim/proxy.py::_workflow_reply` intercepts `companionSuggestionInput.workflowState` locally, mutates `CompanionToolService`, pushes the updated snapshot, and returns a synthetic `{}` HTTP 200. | **Exact request/response contract match**, but our proxy currently shadows upstream unconditionally. |
| **Step Rollback ("Go Back")** | Supported natively: setting an earlier step to `ACTIVE`/`NOT_STARTED` triggers `human_step_revert`, truncates subsequent completed steps, and prunes their variables. | `uim/proxy.py` handles `DONE` step completion and `MANUALLY_EXITED`, plus variable edits; step rollback to `ACTIVE` can be added or delegated to upstream. | **Minor gap in local proxy shim** (easy 5-line addition for local mode; native in upstream). |
| **`executionId` Field** | 1-based `int32` assigned per workflow execution within a conversation (`max_execution_id + 1`). | Currently omitted in `to_native_workflow_state()` (commented as provider-assigned). | **Harmless omission** (proto3 default `0` is accepted by UIM), or can be set to `1`. |
| **Step Tool Execution (`SystemAction`)** | `SystemAction` executes `CesToolSpec` / `ToolsetTool` via Agentis, correlates tool calls to step IDs via FIFO queues (`BuildToolToStepQueues`), and extracts output variables (`OutputVariableMapping`). | Tool calls (`search-knowledge`, `create-case`) run as standalone companion tools (`commit_tool_run`) independent of workflow steps. | **Complementary**. Native `SystemAction` steps unify tool calls directly inside the workflow stepper. |

---

## Part 3: Key Takeaways & Coexistence Roadmap

### 1. Was Our Client/Gateway Design Wildly Different?
**No — our client-side wire contract and state projection (`to_native_workflow_state()`, `uim/proxy.py`, and `companion_event_v1`) match Google's production architecture almost 1:1.**
Because we reverse-engineered the Angular UIM store (`workflow_store.ts`), we arrived at the exact same conclusions that Google's backend C++ engineers implemented in `AccumulateWorkflowExecutionState` and `HydrateWorkflowStateFromDefinition`:
- The wire payload must be a **full `Guidance::WorkflowState` snapshot** (never a partial delta) inside `generateCompanionSuggestionsResponse.companionSuggestion.guidances[]`.
- Human stepper clicks arrive via `AnalyzeContentRequest.companionSuggestionInput.workflowState` with distinct shapes for `RUNNING`, `MANUALLY_EXITED`, step `DONE`, and `stepVariables` edits.
- Asynchronous server-initiated updates must omit `nonce` so `workflow_store.ts` updates `activeWorkflow` without getting stuck on pending request trackers.

### 2. What Changes Once Allowlisted Production Workflows Are Active?
When a conversation profile uses a `CompanionAgent` configured with native `companion_agent_workflow_specs`:

1. **Upstream Pub/Sub Will Deliver Native `workflowState` Snapshots**:
   - `GenerateCompanionSuggestionsResponse` messages arriving on `PubSubManager` will already contain populated `companionSuggestion.guidances[].workflowState` objects generated by Google's `WorkflowAgent`.
   - **Action Needed in `provider_events/normalizer.py`**: Add an extractor in `normalize_pubsub_event()` that checks incoming `generateCompanionSuggestionsResponse.companionSuggestion.guidances[]` for `workflowState`. When present, emit a canonical `companion_event_v1` (`workflow.update`) so the **React cockpit (`gecx:companion-ui=react`)** renders native Google-driven workflows automatically alongside the UIM widget (`gecx:companion-ui=uim`).
2. **Conditional Passthrough in `uim/proxy.py`**:
   - Currently, `uim/proxy.py` intercepts all `AnalyzeContent` requests containing `companionSuggestionInput.workflowState` and handles them against our local `CompanionToolService` (`sop_definitions.json`).
   - For allowlisted production profiles where upstream Dialogflow owns the workflow, `uim/proxy.py` should **forward `companionSuggestionInput.workflowState` directly to upstream Dialogflow** (where `ConvertHumanWorkflowOverrideToEventProto` processes `human_step_complete`, `human_step_revert`, `human_variable_edit`, and `human_override`) instead of short-circuiting locally.
   - We can gate this cleanly per profile (or via a `native_workflows_enabled` flag / profile inspection):
     - **Native Mode (`native_workflows_enabled = True`)**: `uim/proxy.py` passes `workflowState` requests straight through to Dialogflow `AnalyzeContent`; Pub/Sub delivers Google's updated snapshot to both UIM and React.
     - **Gateway / Demo Mode (`native_workflows_enabled = False`)**: `uim/proxy.py` intercepts `workflowState` and drives `CompanionToolService` + `sop_definitions.json` as it does today.
