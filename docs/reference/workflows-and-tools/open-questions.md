# Open Questions for the Workflow Product Team (Answered via `google3` Source Audit)

Answers to these questions decide whether the gateway's internal-delivery workflow synthesis bridge (`to_native_workflow_state` $\rightarrow$ durable `suggestion` commit $\rightarrow$ Socket.IO room relay; see [workflow-state.md](workflow-state.md#4-the-nonce-less-resync-seam--synthesis-bridge)) remains permanent infrastructure or is retired/coexists as a local demo mode when upstream producer support ships.

All seven product-team questions below have been **definitively answered by inspecting Google's production `google3` source code** (see [workflows-prod.md](workflows-prod.md) for the full architectural deep dive and comparison matrix).

---

## Product-Team Questions (Verbatim) & `google3` Source Answers

1. **Producer shape.** When Agent Assist emits workflows server-side, do
   `workflowState`/`suggestedWorkflows` arrive on
   `generateCompanionSuggestionsResponse` over the suggestions feed, or on
   a distinct event type/topic? If distinct, our normalizer and the
   `_UIM_DATA_TYPES` map need a new kind.
   - **Answer (`google3` Ground Truth)**: They arrive **inside `generateCompanionSuggestionsResponse.companion_suggestion.guidances[].workflow_state` over the existing suggestions Pub/Sub notification feed (`new-suggestion-event`)** — NOT a distinct event type or Pub/Sub topic.
   - **Source**: `cloud/ai/contactcenter/assist/service/generate_companion_suggestions_handler.cc` and `cloud/ai/agentis/companion_agent/agents/guidance_agent/guidance_agent.cc`. No new `_UIM_DATA_TYPES` socket event is needed; our normalizer simply inspects `guidances[].workflowState` inside `suggestionResults`.

2. **Request ownership.** Will upstream answer the module's
   `analyzeContent` `workflowState` requests natively? If so our proxy
   intercept must detect real workflow coverage and defer rather than
   shadow it — today it answers everything unconditionally.
   - **Answer (`google3` Ground Truth)**: **Yes — upstream Dialogflow natively answers `AnalyzeContentRequest.companion_suggestion_input.workflow_state` requests.**
   - **Source**: In `GenerateCompanionSuggestionsHandler::ProcessAnalyzeContentRequest` (`generate_companion_suggestions_handler.cc:1482-1491`), `ConvertHumanWorkflowOverrideToEventProto` (`companion_agent_utils.cc:816-920`) translates incoming `workflow_state` overrides into internal `agentis::EventProto` JSON control events (`human_step_complete`, `human_step_revert`, `human_variable_edit`, and `human_override` for `RUNNING` / `MANUALLY_EXITED`), injects them into the Agentis session, and triggers an immediate suggestion update on Pub/Sub.
   - **Impact on Gateway**: `uim/proxy.py` must gate its local `_workflow_reply` interception so that profiles with native `companion_agent_workflow_specs` forward `companionSuggestionInput.workflowState` directly to upstream Dialogflow instead of shadowing it.

3. **Snapshot vs. delta.** Does the real producer emit a full
   `workflowState` snapshot per transition (what our projection does and
   what the module re-derives from) or deltas the client must fold?
   - **Answer (`google3` Ground Truth)**: **The real producer emits a FULL `Guidance::WorkflowState` snapshot per transition on the wire.**
   - **Source**: Although the internal LLM (`WorkflowExecutionAgentModelOutputV1`) outputs turn-by-turn deltas (`current_step`, newly `completed_steps`, delta `step_variables`), the C++ backend runs `AccumulateWorkflowExecutionState` (`workflow_state_accumulator.h:17-53`) followed by `HydrateWorkflowStateFromDefinition` (`common_util.cc:3365`) to merge previous turn state with the model delta, populate the full step catalog, handle rollbacks, and emit a complete `Guidance::WorkflowState` snapshot on Pub/Sub. Our `to_native_workflow_state()` projection matches this wire contract 1:1.

4. **Execution identity.** Are `executionId`s provider-issued? Ours derive
   from `run_index`; a provider-issued id changes the dedup contract.
   - **Answer (`google3` Ground Truth)**: **Yes — `execution_id` is a provider-issued 1-based `int32` (`Guidance::WorkflowState.execution_id = 7`) scoped to each workflow execution within a conversation.**
   - **Source**: `GetCurrentWorkflowExecutionIdFromConversationState` (`common_util.h:196-203`, `common_util.cc:721-765`) assigns `max_execution_id + 1` when starting a new workflow execution, or resumes the existing `execution_id` if an incomplete (`RUNNING`) instance of that workflow exists in conversation history.

5. **SOP authorship.** Does the conversation profile schema expose the
   workflow definition — steps, required variables, outcome notes — or
   does the host keep authoring the catalog? If the profile owns it, our
   `sops.json` catalog becomes a fallback.
   - **Answer (`google3` Ground Truth)**: **Upstream owns the workflow catalog via the `CompanionAgentWorkflow` resource (`google/cloud/dialogflow/v2beta1/companion_agent_workflow.proto`), attached to `CompanionAgent` via `repeated CompanionAgentWorkflowSpec companion_agent_workflow_specs = 11`.**
   - **Source**: Each `CompanionAgentWorkflow` defines `root_step_id` and `repeated CompanionAgentWorkflowStep steps` with conditional transitions (`CompanionAgentWorkflowStepTransition`) and 5 typed actions (`INFORMATIONAL_MESSAGE`, `INFORMATION_COLLECTION`, `MANUAL_ACTION`, `SYSTEM_ACTION`, `END_WORKFLOW`). Our local `sop_definitions.json` catalog serves as the deterministic demo/fallback catalog when a profile does not use allowlisted `companion_agent_workflow_specs`.

6. **Tool calls inside steps.** When a step's action is a gated tool call
   (for example `order_new_card`), does the provider emit it as a
   `toolCalls` entry alongside `workflowState` in one guidance, or as a
   separate suggestion? This decides whether approval cards and stepper
   states can interleave.
   - **Answer (`google3` Ground Truth)**: **Steps with `type = SYSTEM_ACTION` execute tools (`CesToolSpec` / `ToolsetTool`) via Agentis tool execution and correlate them back into the hydrated `WorkflowState` step actions via FIFO queues (`BuildToolToStepQueuesFromWorkflowState` in `common_util.cc:1562-1720`).**
   - **Source**: When a tool call is in `ToolCall::NEEDS_CONFIRMATION`, it appears in the step's correlated tool call record and pauses for confirmation (`answer_record` matching updates the record in-place upon confirmation/completion). Additionally, `OutputVariableMapping` (`companion_agent_workflow.proto:486-519`) extracts JSON field paths from the tool output directly into `step_variables`.

7. **Correlation.** Do real workflow frames carry `latestMessage` /
   `answerRecord` correlation the way suggestion frames do? Our
   synthesized frames have no triggering message to cite.
   - **Answer (`google3` Ground Truth)**: **Yes — real workflow frames are emitted inside standard `GenerateCompanionSuggestionsResponse` envelopes alongside `answer_record` (`projects/.../answerRecords/...`) and `latest_message` correlation.**
   - **Source**: `generate_companion_suggestions_handler.cc`. However, the UIM Angular store (`workflow_store.ts`) keys its active workflow state off `activeGuidance()?.workflowState` and tracks HTTP mutations via request-specific `nonce` values (`_workflowStartNonce`, `_workflowEndNonce`, `_workflowStepUpdateNonce`, `_entityUpdateNonces`), so synthetic frames without `latestMessage` render cleanly in UIM.

---

## Additional Platform & Tooling Open Questions

The following open questions are tracked in active ADLC specifications (see [tool-approval-lifecycle.md](../../../.adlc/spec/tool-approval-lifecycle.md#L199-L208) and [agent-only-tool-data.md](../../../.adlc/spec/agent-only-tool-data.md#L178-L186)):

| Question | Specification Source | Impact |
|---|---|---|
| **Decline control in Google UIM module**: Does Google's UI Modules source have any decline path for Companion tool cards, or plans for one? (Currently the card offers **Run** and **Rerun** but no **Reject**, while the API defines `SuggestionInput.Action.CANCEL`; [.adlc/findings.md 2026-09-14](../../../.adlc/findings.md#L35-L39).) | [tool-approval-lifecycle.md](../../../.adlc/spec/tool-approval-lifecycle.md#L204) | Determines whether the host renders an external Decline control beside a pending UIM proposal or files an upstream bug. |
| **Provider `CONFIRM` parameter limits**: What limits does Agent Assist apply server-side to `CONFIRM` parameters (count, value length), and what does CES do when `CONFIRM` omits a proposed parameter? | [tool-approval-lifecycle.md](../../../.adlc/spec/tool-approval-lifecycle.md#L206) | Currently bounded by the console's own fail-closed limits (`10` parameters, `200` chars/value). |
| **CES session context propagation**: What session context can CES pass to an OpenAPI tool call for model-initiated calls and calls made after `CONFIRM` (`$context.session_id`, `x-ces-session-context`, custom variables, end-user metadata)? | [agent-only-tool-data.md](../../../.adlc/spec/agent-only-tool-data.md#L182) | Governs when session-header fallback resolution (`tool-execution-session-id`) can be tightened to fail-closed binding. |
| **Gateway-supplied `CONFIRM` parameter passthrough**: Does CES pass extra gateway-supplied `CONFIRM` parameters (such as single-use approval references not proposed by the model) through to the tool callback unchanged across all environments? | [agent-only-tool-data.md](../../../.adlc/spec/agent-only-tool-data.md#L184) | Verified in pilot capture; governs strictness of `02-gated-tool-runs-only-with-its-approval`. |
