# Tool Calling Lifecycle & Surface Rendering

This document traces how Companion Agent tool calls travel from Dialogflow and CES through the gateway's authentication and approval gates to the React cockpit and Google UI Modules (`<agent-assist-companion-agent>`).

---

## 1. Delivery Channels: Proactive vs. Reactive

Tool calls arrive on two distinct Dialogflow paths, but both require Pub/Sub notification delivery to function completely.

| Characteristic | Proactive Guidance Path | Reactive Query Path |
|---|---|---|
| **Trigger** | `END_USER` message submitted to `participants:analyzeContent` (`skillTriggeringEvent: CUSTOMER_MESSAGE`). Agent turns yield no proactive guidance ([UIM-5](../qa-log.md#L44), [REQ-A4](../../../middleware/replay/recording-shapes/sources/contracts/tool-contract.md#L89)). | `HUMAN_AGENT` query submitted to `participants:analyzeContent` with `assistQueryParams.isReactiveQuery: true` ([UIM-3](../qa-log.md#L42), [REQ-A3](../../../middleware/replay/recording-shapes/sources/contracts/tool-contract.md#L80)). |
| **Inline REST Response** | Returns `humanAgentSuggestionResults` with partial guidance text and **every `toolCall` silently omitted** ([UIM-1](../qa-log.md#L40), [UIM-2](../qa-log.md#L41), [REQ-A2](../../../middleware/replay/recording-shapes/sources/contracts/tool-contract.md#L74)). | Returns `generateCompanionSuggestionsResponse.answerRecord` with an empty `companionSuggestion: {}` receipt ([UIM-8](../qa-log.md#L54), [UIM-37](../qa-log.md#L147)). |
| **Authoritative Pub/Sub Push** | Publishes `suggestionResults` carrying full `guidances[].toolCalls[]` to the conversation profile's suggestions topic ([REQ-A1](../../../middleware/replay/recording-shapes/sources/contracts/tool-contract.md#L66)). | Publishes `suggestionResults` carrying `reactiveResponse.response`, `toolCalls[]`, and `groundingMetadata` correlated by the inline `answerRecord` ([UIM-37](../qa-log.md#L147), [REQ-I1](../../../middleware/replay/recording-shapes/sources/contracts/tool-contract.md#L535)). |
| **Profile Requirement** | `notificationConfig` with `messageFormat: JSON` on the suggestions topic ([UIM-6](../qa-log.md#L45), [REQ-A6](../../../middleware/replay/recording-shapes/sources/contracts/tool-contract.md#L100)). | Same `notificationConfig` topic required; without it, reactive answers vanish with `200 OK` and zero errors ([UIM-38](../qa-log.md#L148), [REQ-I2](../../../middleware/replay/recording-shapes/sources/contracts/tool-contract.md#L540)). |

---

## 2. Server-Side Execution, Transport & Authentication

The UI module never executes a tool locally. Companion Agent evaluates instructions against the conversation and calls the configured backend endpoint server-side ([ui-module-triggering.md](../google-ui-modules/ui-module-triggering.md#L56-L65), [UIM-7](../qa-log.md#L53)).

### Transport & OIDC Audience Verification
1. **Python Sandbox Tools (`cesToolSpecs`)**:
   - Execute from Google egress without an `Authorization` header (`aud=None`, `iss=None`, `email=None`; [UIM-57](../qa-log.md#L60)).
   - Only resolve resource names matching `apps/*/tools/*` with IDs $\le 36$ characters ([UIM-12](../qa-log.md#L58)).
   - Because they carry no identity, sandbox tools cannot satisfy an OIDC gate on public endpoints.
2. **OpenAPI Toolset Operations (`toolsetTools`)**:
   - Configured with `serviceAgentIdTokenAuthConfig`, causing Google to mint a service-agent OIDC ID token per call (`iss=https://accounts.google.com`, `email=service-*@gcp-sa-ces.iam.gserviceaccount.com`).
   - **Audience Rule**: The token's `aud` claim is the exact **operation URL** (`https://<host>/api/v1/companion-tools/<operation>`, excluding query string), not the toolset's base server URL ([UIM-58](../qa-log.md#L61)). `companion_tools/auth.py` computes the expected audience per route (`REQ-C3`, [gateway-workflow.md](../../../middleware/replay/recording-shapes/sources/contracts/gateway-workflow.md#L70-L82)).
   - **Origin Exemption**: Tool callback routes under `/api/v1/companion-tools/*` bypass the browser `Origin` guard in `main.py` so requests bearing a foreign `Origin` header reach `CompanionToolAuthenticator` instead of failing with `403` ([13-tool-callbacks-reach-their-auth](../../../.adlc/spec/agent-only-tool-data.md#L66)).

### Session Header Correlation (`X-CES-Session-Id`)
- **Constant Placeholder**: Built-in `$context.session_id` resolves to the literal constant `"tool-execution-session-id"` across both sandbox and OpenAPI transports unless the `companion_agent_context_reference` project flag is active ([UIM-13](../qa-log.md#L59)).
- **Schema Requirement**: An OpenAPI toolset operation only receives `X-CES-Session-Id` if its OpenAPI schema declares the header `required: true`. Declaring `required: false` without `x-ces-session-context` causes CES to omit the header completely, resulting in silent `422` validation failures ([UIM-62](../qa-log.md#L62), [REQ-E2](../../../middleware/replay/recording-shapes/sources/contracts/tool-contract.md#L437-L446)).
- **Fallback Visibility**: When `companion_tools/repository.py` resolves a known placeholder session (`tool-execution-session-id` or `gka_end_user_metadata`) to the active call, it logs the fallback by header class without logging secret or session values ([12-tool-session-fallback-logged](../../../.adlc/spec/agent-only-tool-data.md#L65)).

---

## 3. Approval Gates & Agent-Only Security

Approval is a static property of the tool definition (`confirmationRequirement: REQUIRED`), delivered on the wire with `toolCall.state: "NEEDS_CONFIRMATION"` and `toolCallResult: null` ([REQ-C4](../../../middleware/replay/recording-shapes/sources/contracts/tool-contract.md#L183)).

```text
Agent Assist Push ──> Normalizer (bounds & runnable check) ──> Gate Record (monotonic) ──> gate.pending (agent-only)
                                                                                                  │
Agent Clicks Approve ──> POST /api/v1/kit/gate ──> Mint Approval Ref & Strip Reserved Keys        │
                                │                                                                 ▼
                                └──> Dialogflow analyzeContent (suggestionInput: CONFIRM) ──> CES Tool Callback
                                                                                                  │
                                                                                                  ▼
Gateway Tool Route (/api/v1/companion-tools/*) <── Verify Approval Ref & Arg Equality ────────────┘
        │
        └──> Complete RUNNING Gate Placeholder (kit/gate_completion.py) ──> tool.execution COMPLETED
```

### Security & Validation Invariants
1. **Agent-Only Audience (`visible_to: ["agent"]`)**:
   - Every gate record (`running`, `failed`, `completed`), `tool.execution` event, tool argument summary, result preview, and receipt carries the agent audience (`01-gate-tool-events-agent-only`, [agent-only-tool-data.md](../../../.adlc/spec/agent-only-tool-data.md#L62)). Caller SSE streams and replay endpoints filter these server-side ([REQ-J4-r](../../../middleware/replay/recording-shapes/sources/contracts/gateway-workflow.md#L513)).
   - Raw tool arguments and provider resource names never reach the browser; `parameter_summary` keeps parameter keys while masking string values ([REQ-D4-r](../../../middleware/replay/recording-shapes/sources/contracts/gateway-workflow.md#L147-L159), [REQ-D8](../../../middleware/replay/recording-shapes/sources/contracts/gateway-workflow.md#L188)).
2. **Fail-Closed Parameter & Action Bounds**:
   - Proposals exceeding shared parameter bounds (max 10 parameters, max 200 characters per value, no blank string overrides) or targeting unconfigured/foreign actions fail closed as non-actionable cards with a stated reason ([04-approval-parameters-fail-closed](../../../.adlc/spec/tool-approval-lifecycle.md#L71), [05-confirm-only-for-runnable-actions](../../../.adlc/spec/tool-approval-lifecycle.md#L72)).
3. **Single-Use Approval Reference (`CONFIRM`)**:
   - When the agent approves a pending gate via `POST /api/v1/kit/gate`, `kit/service.py` strips case-insensitive reserved keys (such as model-invented session headers or confirmation references), mints a single-use gateway approval reference, merges user parameter overrides onto the server-stored `inputParameters`, and posts `suggestionInput: {action: "CONFIRM", answerRecord, parameters}` to Dialogflow ([02-gated-tool-runs-only-with-its-approval](../../../.adlc/spec/agent-only-tool-data.md#L63), [03-reserved-fields-never-reach-confirm](../../../.adlc/spec/agent-only-tool-data.md#L64), [UIM-71](../qa-log.md#L130)).
   - When CES invokes the gated tool callback (`/api/v1/companion-tools/order-new-card`), the route requires and consumes that single-use approval reference and verifies that the executed arguments match the approved values. Mismatched, missing, or reused references return `403`/`409` without executing the tool ([agent-only-tool-data.md](../../../.adlc/spec/agent-only-tool-data.md#L131-L135)).
4. **Proactive Completion Synthesis (`kit/gate_completion.py`)**:
   - On the reactive path, confirming a tool causes Agent Assist to execute it and publish the completed result to Pub/Sub ([UIM-45](../qa-log.md#L155)).
   - On the **proactive path**, Agent Assist executes the confirmed tool but **publishes no `COMPLETED` `toolCall` event afterward** ([UIM-72](../qa-log.md#L131)). To prevent the execution row from remaining stuck at `RUNNING`, `begin_gate` indexes the placeholder by `(call, tool action)` and the gateway's tool route completes it locally under the same `execution_id` with a configured known-outcome receipt ([REQ-C6b](../../../middleware/replay/recording-shapes/sources/contracts/gateway-workflow.md#L110-L127), [15-completion-receipts-known-outcomes](../../../.adlc/spec/agent-only-tool-data.md#L68)).
5. **Decline (`CANCEL`) & Forward-Only State**:
   - Declining a proposal sends `suggestionInput: {action: "CANCEL", answerRecord}` with empty parameters ([46-agent-can-decline-a-proposal](../../../.adlc/spec/tool-approval-lifecycle.md#L77)). Agent Assist honors `CANCEL` by clearing the pending confirmation, marking the tool cancelled (`"User cancelled tool execution."`), and resuming the agent without running the tool ([UIM-88](../qa-log.md#L63), [58-agent-assist-honors-cancel](../../../.adlc/spec/tool-approval-lifecycle.md#L78)).
   - Gate state is strictly monotonic: duplicate or redelivered provider messages never revert a terminal or confirmed gate to pending ([06-gate-state-never-goes-backwards](../../../.adlc/spec/tool-approval-lifecycle.md#L73)).
   - Terminal provider states (`FAILED` / `CANCELLED`) release the action index so subsequent proposals of the same action can be offered ([07-terminal-provider-state-releases-action](../../../.adlc/spec/tool-approval-lifecycle.md#L74)). Definite failures display their reason without a retry button ([11-failed-approval-shows-reason-without-retry](../../../.adlc/spec/tool-approval-lifecycle.md#L76)).

---

## 4. Surface Rendering: Google UIM vs. React Cockpit

The React cockpit renders canonical `tool.execution` and `gate.pending` events directly. Google's `<agent-assist-companion-agent>` module applies strict client-side deserialization and state derivation rules ([tools.md](../google-ui-modules/tools.md)).

### The Wrapper Floor (`wN` / `toolCallInfo`)
Each element in `guidances[].toolCalls[]` or `reactiveResponse.toolCalls[]` is an instance of class `wN`, which declares **only one field**: `toolCallInfo` (`QN`), containing `{toolCall, toolCallResult}` ([tools.md](../google-ui-modules/tools.md#L107-L135)).
- Fields placed at the top level of `toolCalls[]` are silently discarded by the module's decoder ([UIM-27](../qa-log.md#L100)).
- Every `toolCall` must contain a non-empty `answerRecord`. The module builds a single shared `Map<answerRecord, ViewModel>` (`hk()`) across the entire conversation; a single entry missing `toolCallInfo.toolCall.answerRecord` throws inside `qU()` and breaks tool rendering for the entire conversation ([tools.md](../google-ui-modules/tools.md#L178-L222)).

### Card Mounting Rule (`NEEDS_CONFIRMATION` Only)
- **Inline Tool Cards**: A tool card mounts in the UIM module **if and only if** `toolCall.state === "NEEDS_CONFIRMATION"` ([UIM-26](../qa-log.md#L99), [.adlc/findings.md 2026-09-03](../../../.adlc/findings.md#L5-L9)).
- **`TRIGGERED` Renders Nothing**: Setting `state: "TRIGGERED"` mounts zero cards in any combination—whether paired with `toolCallResult.content`, `toolCallResult.error`, or no result ([.adlc/findings.md 2026-09-03](../../../.adlc/findings.md#L5-L9)).
- **Client-Derived Visual States (`sU()`)**:
  - `NEEDS_CONFIRMATION` + no result $\rightarrow$ `"NOT_LOADING"` (mounts pending card with **Run** button; excluded from Tool history).
  - `NEEDS_CONFIRMATION` + `toolCallResult.content` $\rightarrow$ `"LOADED"` (mounts completed card with green checkmark).
  - `NEEDS_CONFIRMATION` + `toolCallResult.error` $\rightarrow$ `"ERROR"` (mounts error card with Error banner and **Rerun** button). A failed tool with an approved receipt must still map to `toolCallResult.error` so the module does not mislabel it with a green Success badge ([UIM-82](../qa-log.md#L26)).

### UIM Module Quirks & Host Mitigations
1. **Last-Guidance-Only History Rule ([UIM-69](../qa-log.md#L128))**:
   - The module's Tool history (`companion-agent-tool-history`) extracts tool calls **only from the last guidance** of a pushed response. Tool calls attached to earlier guidances in the same push never reach Tool history.
2. **History Keying & Result Requirement ([UIM-73](../qa-log.md#L132))**:
   - Tool history keys rows by `toolCall.answerRecord` and lists an entry only once it carries a non-null `toolCallResult`. Multiple executions sharing one `answerRecord` collapse into a single row (last wins). `analyze-content-adapter.ts` assigns a distinct per-execution `answerRecord` and ensures terminal states carry a result object.
3. **Unbounded Append & Frozen Re-Attachment ([UIM-66](../qa-log.md#L125), [UIM-74](../qa-log.md#L133))**:
   - The provider re-attaches previously executed tool calls to subsequent guidance cards frozen at their original `NEEDS_CONFIRMATION` state ([UIM-74](../qa-log.md#L133)), and the module appends every pushed call without deduplication ([UIM-66](../qa-log.md#L125)). The console bridge resolves attached copies against the kit's latest `toolExecutions` state before pushing once per state transition.
4. **Error Mislabeling in History ([UIM-55](../qa-log.md#L158))**:
   - While inline cards render `toolCallResult.error` with an Error banner, the module's Tool history list labels any populated `toolCallResult` as **Success / Completed**.
5. **No Native Reject Button ([.adlc/findings.md 2026-09-14](../../../.adlc/findings.md#L35-L39))**:
   - The shipped module bundle provides **Run** and **Rerun** buttons (which emit `tool-action-requested` with `action: "CONFIRM"` directly; [.adlc/findings.md 2026-09-07](../../../.adlc/findings.md#L17-L21)) but has no UI control to cancel or reject a pending tool proposal.
6. **Reactive Tool Calls Omitted from Module UI ([.adlc/findings.md 2026-09-07](../../../.adlc/findings.md#L11-L16))**:
   - On the `ANALYZE_CONTENT` path, the module renders `reactiveResponse.response` text and citations but ignores `reactiveResponse.toolCalls` in both chat and Tool history. Companion Replay surfaces reactive tool activity through a labeled host view supplement (`Recorded reactive tool activity · host view`; [tools.md](../google-ui-modules/tools.md#L12-L28)).
