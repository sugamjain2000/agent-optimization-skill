---
type: Reference
description: Complete API reference for the 8 headless React hooks provided by @gecx/companion-kit/react.
---

# Headless React Hooks Reference

The `@gecx/companion-kit/react` package exports eight unstyled, strongly-typed React hooks. They expose reactive state and dispatch actions for Standard Operating Procedures (SOPs), confirmation gates, copilot chat, tool execution telemetry, and session variables.

---

## 1. Root Context & Master Facade

### `useCompanion()`
Returns the complete root state, raw dispatch method, and high-level convenience actions.

```tsx
import { useCompanion } from '@gecx/companion-kit/react';

function MasterControl() {
  const { state, ask, confirmGate, respondToTool, updateBlackboard, reset } = useCompanion();

  return (
    <div>
      <p>Conversation: {state.connection.conversationId}</p>
      <button onClick={() => ask("Summarize caller eligibility")}>Ask Copilot</button>
      <button onClick={reset}>Reset Session</button>
    </div>
  );
}
```

---

## 2. Granular Specialized Hooks

### `useCompanionWorkflow()`
Exposes the active Standard Operating Procedure (SOP) state machine, step progression, and completion status.

```tsx
import { useCompanionWorkflow } from '@gecx/companion-kit/react';

function WorkflowStepper() {
  const { workflow, steps, activeStep, activeStepIndex, isComplete } = useCompanionWorkflow();

  if (!workflow) return <p>No active SOP playbook</p>;

  return (
    <ol className="stepper">
      {steps.map((step, idx) => (
        <li key={step.id} data-step-state={step.state}>
          <span>{idx + 1}. {step.displayName}</span>
          <span>[{step.state}]</span>
        </li>
      ))}
    </ol>
  );
}
```

### `useCompanionGate()`
Exposes pending human-in-the-loop confirmation gates for high-risk tool operations.

```tsx
import { useCompanionGate } from '@gecx/companion-kit/react';

function GateBar() {
  const { pendingGates, approve, reject } = useCompanionGate();

  if (pendingGates.length === 0) return null;

  return (
    <div className="gate-banner">
      {pendingGates.map((gate) => (
        <div key={gate.gateId} data-risk-level={gate.riskLevel}>
          <p><strong>Action Required:</strong> {gate.actionDescription}</p>
          <button onClick={() => approve(gate.gateId)}>Authorize Action</button>
          <button onClick={() => reject(gate.gateId)}>Reject</button>
        </div>
      ))}
    </div>
  );
}
```

### `useCompanionGuidance()`
Exposes dynamic coaching guidance, compliance reminders, and clickable suggested replies.

```tsx
import { useCompanionGuidance } from '@gecx/companion-kit/react';

function GuidanceDeck() {
  const { activeGuidance, suggestedReplies, checklist } = useCompanionGuidance();

  return (
    <div className="guidance-deck">
      {activeGuidance && <p className="coach-note">{activeGuidance}</p>}
      <div className="quick-replies">
        {suggestedReplies.map((reply, i) => (
          <button key={i} onClick={() => navigator.clipboard.writeText(reply)}>
            "{reply}"
          </button>
        ))}
      </div>
    </div>
  );
}
```

### `useCompanionTools()`
Tracks server-side tool execution telemetry and provides response dispatchers for client-side tools.

```tsx
import { useCompanionTools } from '@gecx/companion-kit/react';

function ToolTelemetry() {
  const { executedTools, pendingTools, latestToolResult, respondToTool } = useCompanionTools();

  return (
    <ul className="tool-log">
      {executedTools.map((tool) => (
        <li key={tool.id}>
          <code>{tool.name}</code>: {tool.status}
        </li>
      ))}
    </ul>
  );
}
```

### `useCompanionScratchpad()`
Accesses and mutates the session blackboard (slot-filled variables such as `member_id`, `claim_number`).

```tsx
import { useCompanionScratchpad } from '@gecx/companion-kit/react';

function BlackboardViewer() {
  const { blackboard, updateBlackboard, getVariable } = useCompanionScratchpad();

  return (
    <div className="scratchpad">
      <h4>Session Blackboard</h4>
      <pre>{JSON.stringify(blackboard, null, 2)}</pre>
      <button onClick={() => updateBlackboard({ verified: true })}>
        Mark Verified
      </button>
    </div>
  );
}
```

### `useCompanionCitations()`
Manages grounding source citations emitted during knowledge search or reactive copilot answers.

```tsx
import { useCompanionCitations } from '@gecx/companion-kit/react';

function CitationList() {
  const { citations, selectedCitation, selectCitation } = useCompanionCitations();

  return (
    <div className="citations">
      {citations.map((cite, i) => (
        <a key={i} href={cite.uri} target="_blank" rel="noreferrer" onClick={() => selectCitation(cite)}>
          [{i + 1}] {cite.title}
        </a>
      ))}
    </div>
  );
}
```

### `useCompanionConnection()`
Exposes stream connection status, active generation state, and turn telemetry.

```tsx
import { useCompanionConnection } from '@gecx/companion-kit/react';

function StatusBar() {
  const { isConnected, isStreaming, isGenerating, lastTurnIndex } = useCompanionConnection();

  return (
    <div className="status-bar">
      <span>Status: {isConnected ? "Connected" : "Disconnected"}</span>
      <span>Turn: #{lastTurnIndex}</span>
      {isGenerating && <span className="spinner">AI Thinking...</span>}
    </div>
  );
}
```

---

## Related

- [overview.md](overview.md) — Runtime overview.
- [wire-protocol.md](wire-protocol.md) — Event payload schemas and Field 10 mapping.
- [observability-and-telemetry.md](observability-and-telemetry.md) — Telemetry, token budgets, and BigQuery analytics.
