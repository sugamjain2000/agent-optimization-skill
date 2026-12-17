---
type: Architecture
description: Architecture of the Companion Agent runtime engine, dual-fiber router, state machine persistence, and sandboxed tool execution.
---

# Companion Agent Runtime Architecture

The Google Cloud Customer Engagement Suite (CES) Companion Agent runtime is an on-the-rails, deterministic copilot engine designed for contact center operations. It manages multi-turn agent guidance, slot-filled blackboard parameter state, dynamic checklist progression, and sandboxed tool execution.

---

## 1. Engine Architecture & Subsystems

The backend runtime orchestrates several core modules:

```
companion_runtime/
├── coordinator/                    # Top-level coordinator and session life cycle
├── router/                         # Prefix sniffer (HUMAN_AGENT_INQUIRY:) & fiber dispatch
├── guidance/
│   ├── supervisor.cc               # Proactive supervisor loop
│   ├── instruction_agent.cc        # SOP compliance, playbooks, and dynamic checklists
│   ├── knowledge_agent.cc          # Agentic RAG / Vertex AI Search retrieval
│   └── workflow_agent.cc           # Deterministic state machine & step transition logic
├── reactive/
│   └── reactive_agent.cc           # On-demand copilot (NoHistoryStrategy out-of-band state)
└── tools/
    └── tool_proxy.cc               # Sandboxed tool executor & confirmation gate manager
```

---

## 2. Dual-Fiber Routing Architecture

The `RouterAgent` inspects incoming conversational turns and delegates to two independent execution fibers:

```mermaid
flowchart TD
    Turn[Incoming Conversational Turn] --> Sniff{Contains\nHUMAN_AGENT_INQUIRY:?}
    
    Sniff -->|No: Ambient Audio / Chat Turn| Proactive[Proactive Guidance Supervisor]
    Sniff -->|Yes: Advocate Copilot Query| Reactive[Reactive Copilot Agent]
    
    subgraph Proactive Pipeline
        Proactive --> MatchSOP[Match Active Playbook / SOP]
        MatchSOP --> EvalDAG[Advance Step State Machine]
        EvalDAG --> ExecTools[Execute Sandboxed Tools]
        GateCheck{Requires\nConfirmation?} -->|Yes| EmitGate[Emit Confirmation Gate Event]
        GateCheck -->|No| EmitGuidance[Emit Guidance & Suggested Replies]
        ExecTools --> GateCheck
    end
    
    subgraph Reactive Pipeline
        Reactive --> CompileState[Compile Absolute State: NoHistoryStrategy]
        CompileState --> GroundSearch[Vertex AI Search / Knowledge Stores]
        GroundSearch --> GenAnswer[Generate Answer with Citations]
    end
    
    EmitGate --> Field10[GenerateCompanionSuggestionsResponse]
    EmitGuidance --> Field10
    GenAnswer --> Field10
```

### Proactive Guidance Fiber
- **Trigger**: Every ambient caller or advocate utterance.
- **Role**: Continuously tracks conversation progress against predefined Standard Operating Procedures (SOPs).
- **Execution**: Evaluates deterministic conditions (`StepState`: `NOT_STARTED` $\rightarrow$ `IN_PROGRESS` $\rightarrow$ `COMPLETED`).
- **Tool Sandbox**: Automatically triggers server-side tools (`TRIGGERED`) or pauses on high-risk operations (`NEEDS_CONFIRMATION`).

### Reactive Copilot Fiber
- **Trigger**: Explicit advocate prompts prefixed with `HUMAN_AGENT_INQUIRY:`.
- **Role**: Serves as the operator's sidekick for ad-hoc policy lookups, product comparisons, or CRM queries.
- **State Reconciliation (`NoHistoryStrategy`)**: The reactive engine does not rely on transient client-side message history. On every inquiry, it compiles an absolute ground-truth snapshot from the session blackboard, completed tool execution cache, and active SOP step context.

---

## 3. Sandboxed Tool Execution and Confirmation Gates

All tools execute server-side in an isolated runtime environment. Tools are partitioned by risk profile:

```mermaid
sequenceDiagram
    autonumber
    participant React as React UI (@gecx/companion-kit)
    participant BFF as Python FastAPI BFF
    participant CES as Companion Engine
    participant Tool as Backend CRM / Claims Tool

    Note over React,CES: Proactive Step: "Submit Prior Authorization" (Risk: HIGH)
    CES->>Tool: Evaluate Pre-Conditions
    Tool-->>CES: Pre-conditions met
    CES-->>BFF: Field 10 (confirmationGate: { gateId: "gate-01", riskLevel: "HIGH" })
    BFF-->>React: SSE: gatePending { gateId: "gate-01", description: "Submit Prior Auth #PA-99" }
    
    Note over React: UI renders confirmation dialog / button
    React->>BFF: POST /gate { gateId: "gate-01", decision: "APPROVED" }
    BFF->>CES: ResumeToolExecution(gateId="gate-01")
    CES->>Tool: Execute Mutation (POST /claims)
    Tool-->>CES: { status: "SUCCESS", auth_id: "PA-9921" }
    CES-->>BFF: Field 10 (stepState: "COMPLETED", blackboard: { auth_id: "PA-9921" })
    BFF-->>React: SSE: workflowUpdated { activeStep: next }
```

1. **Passive Telemetry (`TRIGGERED`)**: Read-only queries (such as checking member eligibility or searching policies) execute immediately. The result is emitted down the stream to populate the blackboard and inform subsequent SOP steps.
2. **Interactive Gates (`NEEDS_CONFIRMATION`)**: High-risk mutations (such as processing refunds or submitting claims) pause execution. The engine emits a `confirmationGate` descriptor and suspends the sub-branch until the advocate approves or rejects the action via the client.

---

## Gotchas

### Race Conditions in Ambient Transcription
- **Symptom**: Reactive copilot answers appear to answer a previous turn's question.
- **Root Cause**: High-frequency audio STT chunk streaming interleaving with reactive queries.
- **Fix**: The backend uses `NoHistoryStrategy` to compile the ground-truth snapshot at turn execution time, discarding out-of-order partial STT tokens.

---

## Related

- [overview.md](overview.md) — Companion Kit runtime concepts.
- [wire-protocol.md](wire-protocol.md) — Event payload definitions and Field 10 JSON mapping.
- [react-hooks.md](react-hooks.md) — React hook integration reference.
- [observability-and-telemetry.md](observability-and-telemetry.md) — Telemetry, token budgets, and BigQuery analytics.
