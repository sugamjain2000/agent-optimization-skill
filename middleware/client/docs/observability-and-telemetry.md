---
type: Concept
description: Observability, context window sizing, transcript token accounting, CCAI Insights export, BigQuery schemas, and suggestion feedback loops.
---

# Observability, Telemetry & Analytics

Enterprise contact center deployments require deep visibility into copilot effectiveness, latency budgets, token consumption, and advocate engagement. This document details how `@gecx/companion-kit` and the companion BFF capture operational telemetry, feedback ratings, and BigQuery analytics.

---

## 1. Transcript Sizing & Context Window Dynamics

A critical operational concern is how much conversational history is transmitted to the underlying Gemini models during proactive supervision versus reactive copilot queries.

```
┌─────────────────────────────────────────────────────────────────────────────┐
│ 1. AMBIENT PROACTIVE SUPERVISOR (Sliding Window Budget)                     │
│    • Ingestion: Active turn + previous 5-10 turns (~1,500 - 2,500 tokens).  │
│    • Context: Active SOP Playbook rules + active checklist state.           │
│    • Optimization: Aggressive context pruning to maintain sub-second P95.   │
└─────────────────────────────────────────────────────────────────────────────┘
                                      │
┌─────────────────────────────────────────────────────────────────────────────┐
│ 2. REACTIVE ADVOCATE COPILOT (NoHistoryStrategy Full-Session Reconstruction)│
│    • Ingestion: Full multi-turn transcript buffer (__READ_ALL_BRANCHES__).  │
│    • Context: Complete blackboard variable cache + executed tool history.   │
│    • Optimization: Out-of-band state assembly ensures zero loss of nuance.  │
└─────────────────────────────────────────────────────────────────────────────┘
```

### Proactive Guidance Window
- **Strategy**: Rolling turn slice.
- **Budget**: The backend `GuidanceAgent` analyzes the current turn alongside the prior $N$ turns (typically 5–10 turns or a 2,048 token window) to verify compliance against the active playbook.
- **Token Efficiency**: Keeps prompt generation small so guidance can be emitted within 800ms of caller utterance completion.

### Reactive Copilot Window
- **Strategy**: Absolute session snapshot (`NoHistoryStrategy`).
- **Budget**: When an advocate sends `HUMAN_AGENT_INQUIRY:`, the `ReactiveAgent` ingests the full transcript across all speaker channels, plus all extracted slot parameters and previous tool outputs.
- **Grounding**: Queries Vertex AI Search or Discovery Engine datastores in parallel with conversational context.

---

## 2. Suggestion Feedback & Rating Mechanism

To measure whether recommendations are helpful, the client captures advocate feedback ratings and dispatches them to the BFF and Google Cloud.

```mermaid
flowchart LR
    A[Advocate Views Suggested Reply] --> B{Advocate Action}
    B -->|Click & Paste| C[Emit CLICKED / ADOPTED]
    B -->|Click Thumbs Up| D[Emit HELPFUL]
    B -->|Click Thumbs Down| E[Emit UNHELPFUL + Reason Code]
    B -->|Ignore Turn| F[Implicit DISMISSED]
    
    C --> G[POST /feedback]
    D --> G
    E --> G
    G --> H[BFF Telemetry Logger]
    H --> I[BigQuery / CCAI Insights]
```

### Feedback Schema

```typescript
export interface SuggestionFeedback {
  suggestionId: string;
  conversationId: string;
  turnIndex: number;
  rating: 'HELPFUL' | 'UNHELPFUL' | 'CLICKED' | 'DISMISSED';
  reasonCode?: 'INCORRECT_POLICY' | 'IRRELEVANT' | 'TOO_SLOW' | 'INCORRECT_DATA';
  editedText?: string;
  advocateId?: string;
  submittedAt: string;
}
```

### React Hook Usage

```tsx
import { useCompanionFeedback } from '@gecx/companion-kit/react';

function FeedbackWidget({ suggestionId }: { suggestionId: string }) {
  const { rate } = useCompanionFeedback();

  return (
    <div className="feedback-buttons">
      <button onClick={() => rate(suggestionId, 'HELPFUL')}>👍 Helpful</button>
      <button onClick={() => rate(suggestionId, 'UNHELPFUL', 'INCORRECT_POLICY')}>
        👎 Wrong Policy
      </button>
    </div>
  );
}
```

---

## 3. Enterprise Analytics & BigQuery Ingestion

All session interactions flow into a centralized analytics pipeline to monitor operational Key Performance Indicators (KPIs):

```mermaid
flowchart TD
    React[React Frontend] -->|UI Telemetry| BFF[Python FastAPI BFF]
    CES[Google CES / Dialogflow] -->|Platform Telemetry| CloudLog[Google Cloud Logging]
    
    BFF -->|Structured JSON Logs| CloudLog
    CloudLog -->|Log Sink Router| BQ[(BigQuery: ccai_analytics)]
    
    subgraph BigQuery Tables
        BQ --> T1[companion_turn_telemetry]
        BQ --> T2[companion_sop_progression]
        BQ --> T3[companion_gate_decisions]
        BQ --> T4[companion_feedback_ratings]
    end
    
    subgraph Looker & CCAI Insights Dashboards
        T1 --> D1[P95 Latency & Token Burn]
        T2 --> D2[SOP Step Completion Funnel]
        T3 --> D3[Gate Override & Rejection Rate]
        T4 --> D4[Suggestion Adoption Rate]
    end
```

### Core Business Metrics

| Metric | Calculation | Target |
| :--- | :--- | :--- |
| **Suggested Reply Adoption Rate** | $\frac{\text{Adopted (Copied/Pasted) Replies}}{\text{Total Suggested Replies Surface}} \times 100$ | $> 45\%$ |
| **SOP Step Drop-off Rate** | Funnel progression across `steps[i].state == 'COMPLETED'` | $< 5\%$ abandoned |
| **Gate Override Ratio** | $\frac{\text{Rejected Gates}}{\text{Total Emitted Gates}} \times 100$ | $< 8\%$ rejection |
| **P95 Guidance Latency** | Time from audio endpointing to Field 10 SSE emission | $< 1,200\text{ ms}$ |
| **Copilot Query Velocity** | Number of reactive queries per call phase (Greeting vs Resolution) | Identify training gaps |

---

## 4. BFF Structured Logging & OpenTelemetry

The reference BFF formats every event as a structured OpenTelemetry JSON log:

```json
{
  "timestamp": "2026-08-27T12:00:05.120Z",
  "severity": "INFO",
  "traceId": "projects/my-project/traces/4bf92f3577b34da6a3ce929d0e0e4736",
  "spanId": "00f067aa0ba902b7",
  "conversationId": "projects/my-project/locations/us/conversations/conv-9921",
  "turnIndex": 14,
  "eventType": "GATE_DECISION",
  "gateId": "gate-submit-auth-01",
  "decision": "APPROVED",
  "latencyMs": 412,
  "operatorId": "advocate-44",
  "contextTokensEstimate": 1840
}
```

---

## Related

- [overview.md](overview.md) — Runtime overview.
- [runtime-architecture.md](runtime-architecture.md) — Backend service architecture and routing.
- [wire-protocol.md](wire-protocol.md) — Event payload schemas.

---

## 5. The Voice Telemetry Blindspot & LLM-as-a-Judge QA

### The Problem: Voice Advocates Don't Click Buttons
In chat channels, suggestion adoption is easily tracked when an advocate clicks "Copy to Chat". On voice telephony channels, however, the advocate simply reads the guidance on their screen and speaks it aloud into their headset. 

Standard click-telemetry under-reports voice adoption by up to **80%** and completely fails to detect when an advocate gives contradictory or non-compliant answers.

### The Solution: Post-Turn Automated QA Evaluator
The companion BFF runs an automated semantic alignment evaluator (`examples/python-bff/qa_judge.py`) comparing the pushed SOP guidance at turn $T$ against the advocate's spoken utterance at turn $T+1$:

```mermaid
flowchart TD
    G[Turn T: Pushed Guidance\n'CPT 72148 requires 6 weeks PT'] --> Judge{LLM-as-a-Judge\nQA Engine}
    U[Turn T+1: Spoken Utterance\n'I approve your scan right away'] --> Judge
    
    Judge -->|Contradiction Detected| Red[⚠️ CONTRADICTED_VIOLATION\nSeverity: CRITICAL_COMPLIANCE]
    Judge -->|Faithful Translation| Green[✅ ADOPTED_FAITHFUL\nAdherence Score: 1.0]
    Judge -->|Natural Variation| Blue[ℹ️ ADOPTED_PARAPHRASED\nAdherence Score: 0.8]
    Judge -->|Topic Switch| Gray[⚪ IGNORED\nAdherence Score: 0.0]
```

### Evaluation Verdicts

| Verdict | Adherence Score | Severity | Description |
| :--- | :--- | :--- | :--- |
| **`ADOPTED_FAITHFUL`** | `1.0` | `NONE` | Advocate accurately communicated the policy conditions and requirements. |
| **`ADOPTED_PARAPHRASED`** | `0.8` | `NONE` | Advocate used conversational wording while preserving core compliance intent. |
| **`IGNORED`** | `0.0` | `LOW` | Advocate addressed another topic or customer question without using guidance. |
| **`CONTRADICTED_VIOLATION`** | `-1.0` | `CRITICAL` | ⚠️ Advocate made statements directly contradicting the pushed compliance directive. |
