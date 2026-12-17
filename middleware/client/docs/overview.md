---
type: Concept
description: Overview of the Companion Kit (@gecx/companion-kit) runtime, dual-stream copilot architecture, and state synchronization model.
---

# Companion Agent Runtime Overview

The `@gecx/companion-kit` runtime is an unstyled, headless TypeScript client SDK and state synchronization library for Google Cloud Customer Engagement Suite (CES), Dialogflow v2beta1, and Agent Assist. It abstracts streaming transport, dual-fiber conversation routing, sandboxed tool execution, and Standard Operating Procedure (SOP) state machines into reactive primitives for custom web frontends, desktop cockpits, and CRM widgets.

---

## What It Is

Conventional conversational AI SDKs assume a single turn-based thread between one human and one bot. An enterprise contact center copilot operates across three simultaneous interaction streams:

1. **Ambient Conversation Stream**: The live customer-to-advocate dialogue (audio/speech-to-text turns).
2. **Proactive Guidance Fiber**: A background supervisor that monitors transcript turns, advances deterministic SOP checklists, executes sandboxed server-side tools, and pushes compliance guidance.
3. **Reactive Copilot Fiber**: An on-demand assistant that answers advocate queries (`HUMAN_AGENT_INQUIRY:`) without interrupting the customer conversation.

`@gecx/companion-kit` provides the headless state machine and transport adapter to multiplex these streams over a single Server-Sent Events (SSE) or WebSocket connection.

---

## How It Works

```mermaid
flowchart TD
    subgraph Audio & Transcript Channel
        A[Customer / Advocate Audio] -->|Live STT Stream| B[Google CES / Dialogflow v2beta1]
    end

    subgraph Dual-Loop Companion Engine
        B -->|Ambient Transcript Turns| C[Proactive Guidance Supervisor]
        B -->|Field 10 Envelope| D[GenerateCompanionSuggestionsResponse]
        C -->|SOP DAG Progression| D
        C -->|Sandboxed Server Tools| D
    end

    subgraph Backend-for-Frontend
        D -->|gRPC / HTTP Stream| E[Python FastAPI BFF]
        E -->|SSE Stream /stream| F[Headless Client Transport]
    end

    subgraph Frontend Application
        F --> G[CompanionState Reducer]
        G --> H[useCompanionWorkflow]
        G --> I[useCompanionGate]
        G --> J[useCompanionTools]
        G --> K[useCompanionGuidance]
        G --> L[useCompanionScratchpad]
        
        M[Advocate Chat Box] -->|POST /inquiry| E
        N[Gate Confirm Button] -->|POST /gate| E
    end
```

### 1. Dual-Stream Multiplexing
The runtime manages both proactive SOP progression and reactive chat inquiries over a single downstream event stream. State updates are reconciled additively into a unified `CompanionState` object.

### 2. Headless by Design
The library ships zero CSS classes, zero design tokens, and zero UI component wrappers. Consumer applications bind standard HTML elements or design systems (such as `assistant-ui` or Tailwind CSS) directly to reactive hooks using `data-*` state attributes.

### 3. Server-Side Execution with Human-in-the-Loop Gates
Backend tools execute within the server-side environment. When a tool requires authorization (such as committing a claim or processing a refund), the runtime emits a confirmation gate event and pauses the execution branch until the operator clicks approve or reject.

---

## When to Use It

| Scenario | Recommendation |
| :--- | :--- |
| Custom CRM integration (Salesforce LWC, Genesys Cloud, internal React cockpit) | **Use `@gecx/companion-kit`**. Full control over DOM, styling, and event lifecycle. |
| Need deterministic SOP compliance and step-by-step checklist tracking | **Use `@gecx/companion-kit`**. Ingests Field 10 `companionAgentWorkflows` natively. |
| Quick prototype using Google's default slide-over UI widget | **Use `<chat-messenger>` from `gstatic.com`**. Minimal setup, but constrained by Shadow DOM styling boundaries. |

---

## Gotchas

### Stale Blackboard Overwrites
- **Symptom**: Earlier slot-filled customer variables (e.g. `member_id`) disappear from the UI when a new turn arrives.
- **Root Cause**: The LLM emitted an empty `collectedVariables` map on an unrelated turn.
- **Fix**: The client state reducer enforces additive parameter merging, only updating non-null, non-empty keys.

### Shadow DOM Piercing Breakage
- **Symptom**: CRM styling rules fail to apply to chat bubbles or buttons.
- **Root Cause**: Attempting to style Google's pre-baked `<chat-messenger>` via CSS overrides across Shadow DOM boundaries.
- **Fix**: Replace the pre-baked widget with `@gecx/companion-kit` hooks rendered directly in your application's React tree.

---

## Related

- [runtime-architecture.md](runtime-architecture.md) — Backend service architecture, dual-fiber routing, and execution contracts.
- [wire-protocol.md](wire-protocol.md) — Event payload schemas, Field 10 mapping, and tool response loopbacks.
- [react-hooks.md](react-hooks.md) — Reference documentation for the React hook suite.
- [observability-and-telemetry.md](observability-and-telemetry.md) — Token accounting, latency budgets, and BigQuery analytics.
