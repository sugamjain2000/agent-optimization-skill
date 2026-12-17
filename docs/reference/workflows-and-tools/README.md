# Workflows and Tool Calling Reference

This reference describes how Agent Assist Companion tool calls and Standard Operating Procedure (SOP) workflows execute, persist, and reach both the React cockpit and Google UI Modules (`<agent-assist-companion-agent>`).

---

## Central Mental Model: One Durable Record, Two Disjoint Consumers

Every workflow transition and tool execution state change is committed atomically to **one durable run record** in the gateway (`companion_tools/repository.py::commit_workflow` and `companion_tools/service.py`). That single authority feeds **two disjoint consumer wires**:

```text
                       ┌──────────────────────────────────────────────────────┐
                       │             Gateway Durable Authority                │
                       │  companion_tools/repository.py :: commit_workflow    │
                       │  companion_tools/service.py    :: CompanionToolService│
                       └──────────────────────────┬───────────────────────────┘
                                                  │
                    ┌─────────────────────────────┴─────────────────────────────┐
                    ▼                                                           ▼
   ┌─────────────────────────────────┐                         ┌─────────────────────────────────┐
   │  Consumer 1: Typed Event Stream │                         │ Consumer 2: Provider Socket.IO  │
   │       (companion_event_v1)      │                         │         (/api/v1/uim)           │
   └────────────────┬────────────────┘                         └────────────────┬────────────────┘
                    │                                                           │
  • SSE + sequence catch-up stream                            • Socket.IO room per conversation
  • Emits privacy-safe canonical events:                      • Relays provider-shaped envelopes:
    - workflow.update (workflow_state)                          - human-agent-assistant-event
    - tool.execution  (tool_execution)                          - conversation-lifecycle-event
    - gate.pending    (gate_pending)                          • Filtered by _UIM_DATA_TYPES
  • Consumed by @gecx/companion-kit reducer                   • Consumed by Google's connector
    and React cockpit (gecx:companion-ui=react)                 (common.js + companion_agent.js)
                                                              • Derives workflow & tool UI
                                                                client-side from its AnalyzeContent
                                                                request/response journal (bX())
```

### 1. Typed `companion_event_v1` Stream (Kit & React Surface)
- **Contract**: Defined in `@gecx/companion-kit` (`middleware/client/src/core/types.ts`) and mirrored in `middleware/gateway/src/companion_gateway/events/models.py` (see [event-contract.md](../event-contract.md)).
- **Delivery**: Contiguous per-conversation sequence over SSE with incremental catch-up (`GET /api/demo/conversations/{id}/events?afterSequence=N`).
- **Privacy & Audience**: Never carries raw provider payloads, tool arguments, or full provider resource names. Tool telemetry (`tool.execution`, `gate.pending`) and workflow snapshots (`workflow.update`) carry `visible_to: ["agent"]` so caller streams never receive agent-only state.
- **Behavior**: Both CES model-driven tool calls and human-driven cockpit actions update the durable record and append `workflow.update` / `tool.execution` events. The React surface renders these directly.

### 2. Provider-Shaped Socket.IO Frames (Google UIM Surface)
- **Contract**: Google's `<agent-assist-companion-agent>` custom element (`v1/common.js` SHA-256 `49998768...`, `v1/companion_agent.js` SHA-256 `24091679...`; pinned in [.adlc/findings.md](../../../.adlc/findings.md#L41-L45)) does not consume `companion_event_v1` (see [uim-transport.md](../uim-transport.md)).
- **Delivery**: Listens on a Socket.IO room (`/api/v1/uim/socket.io`) for `human-agent-assistant-event` and `conversation-lifecycle-event` frames relayed by `provider_events/application.py::_UIM_DATA_TYPES`, and issues Dialogflow-shaped `v2beta1` REST calls (`:analyzeContent`) through the gateway's catch-all proxy (`uim/proxy.py`).
- **Client-Side Derivation**: The module maintains an append-only journal (`bX()`) of `:analyzeContent` request/response pairs per conversation. Every visual element—suggested workflow cards, active steppers, tool confirmation cards, and tool history rows—is computed client-side by scanning that journal.
- **The Relay Gap**: Because a model-driven workflow commit (`start-workflow`, `advance-workflow`) emits `workflow.update` (a typed kit event) rather than a provider Pub/Sub event, it bypasses `_UIM_DATA_TYPES`. Without an explicit provider-shaped Socket.IO push, the UIM room receives zero frames and its stepper remains stale (verified in `verify/live_uim_workflow.py` and [.adlc/findings.md](../../../.adlc/findings.md#L47-L51), 2026-09-19).

---

## Reference Index

| Document | Scope |
|---|---|
| **[tool-calling.md](tool-calling.md)** | End-to-end tool call lifecycle: proactive vs. reactive Pub/Sub delivery, CES sandbox vs. OpenAPI OIDC authentication, session header correlation, approval gate security (`CONFIRM` / `CANCEL`), proactive completion synthesis, and UIM vs. React rendering rules. |
| **[workflow-state.md](workflow-state.md)** | SOP workflow run lifecycle: gateway state machine rules, React and native UIM stepper request routing, the verified live UIM staleness gap (`verify/live_uim_workflow.py`), REST bootstrap preconditions, and the nonce-less `workflowState` resync seam. |
| **[workflows-prod.md](workflows-prod.md)** | Production `google3` Companion Agent workflow architecture (`CompanionAgentWorkflow` proto, server-side `WorkflowAgent` delta-to-snapshot accumulation, `AnalyzeContent` human overrides) and direct 1:1 comparison matrix against our client/gateway design. |
| **[open-questions.md](open-questions.md)** | Product-team questions paired with definitive `google3` source code answers governing how local gateway synthesis coexists with allowlisted upstream production workflows. |

## Related Architecture & Contract Sources

- [Canonical Event Contract (`companion_event_v1`)](../event-contract.md)
- [UIM Transport & Surface Composition](../uim-transport.md)
- [Google UI Modules — Tools Reference](../google-ui-modules/tools.md)
- [Google UI Modules — Workflows Reference](../google-ui-modules/workflows.md)
- [Google UI Modules — Triggering & Events](../google-ui-modules/ui-module-triggering.md)
- [Pinned Provider & Relay Contracts](../../../middleware/replay/recording-shapes/sources/contracts/tool-contract.md) (cite-only source fixtures)
