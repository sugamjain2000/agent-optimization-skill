---
type: Concept
description: Architecture, event schemas, and implementation guide for capturing operational telemetry, Firestore metrics, and live effectiveness dashboards via the Companion BFF.
---

# Companion Operations & Telemetry Architecture

This document describes how the Backend-for-Frontend (BFF) extracts, aggregates, and renders operational effectiveness metrics—such as suggestion adoption rate, confirmation gate decisions, and SOP step progression—without waiting for Google Cloud Console updates.

---

## 1. The BFF Telemetry Extraction Architecture

While Google Dialogflow and CCAI log raw turns to Cloud Logging, contact center engineering teams often need real-time dashboards to monitor advocate adoption, latency, and compliance.

Capturing these interactions at the **Python FastAPI BFF layer** offers immediate benefits:
* **Zero Lag**: Aggregates interaction KPIs in memory or in Firestore in sub-milliseconds.
* **Granular Tracking**: Correlates advocate button clicks (gate approvals, feedback thumbs) with specific conversation turns.
* **Custom UI Rendering**: Exposes lightweight REST endpoints (`/analytics/summary`, `/analytics/events`) for custom monitoring cockpits.

```mermaid
flowchart TD
    subgraph Frontend Client
        React[React Cockpit / @gecx/companion-kit] -->|POST /gate| BFF
        React -->|POST /inquiry| BFF
        React -->|POST /feedback| BFF
    end

    subgraph Python BFF Telemetry Engine
        BFF[FastAPI Server] --> Store[(TelemetryStore: In-Memory / Firestore)]
        Store --> API1[GET /analytics/summary]
        Store --> API2[GET /analytics/events]
        Store --> API3[GET /analytics/sop-funnel]
    end

    subgraph Enterprise Analytics
        Store -.->|Async Batch| BQ[(BigQuery: ccai_analytics)]
        Store -.->|Real-Time Sink| Fire[(Google Cloud Firestore)]
    end

    subgraph Monitoring UIs
        API1 --> Dash[Ops & Effectiveness Dashboard]
        API2 --> Dash
    end
```

---

## 2. Event Schemas for End-User Rendering

The BFF records four core telemetry event types:

### A. Confirmation Gate Decision (`GATE_DECISION`)
Captures operator interaction with high-risk server-side tools.

```json
{
  "id": "evt_1724760000000_1",
  "conversationId": "projects/my-project/locations/us/conversations/conv-9921",
  "turnIndex": 12,
  "timestamp": "2026-08-27 12:45:10",
  "eventType": "GATE_DECISION",
  "payload": {
    "gate_id": "gate-submit-auth-01",
    "decision": "APPROVED",
    "risk_level": "HIGH",
    "time_to_decision_ms": 2150,
    "overrides": null
  }
}
```

### B. Suggestion Feedback & Rating (`SUGGESTION_FEEDBACK`)
Captures advocate qualitative evaluation of proactive guidance or suggested replies.

```json
{
  "id": "evt_1724760000000_2",
  "conversationId": "projects/my-project/locations/us/conversations/conv-9921",
  "turnIndex": 13,
  "timestamp": "2026-08-27 12:45:32",
  "eventType": "SUGGESTION_FEEDBACK",
  "payload": {
    "suggestion_id": "guidance-auth-check",
    "rating": "HELPFUL",
    "reason_code": null,
    "edited_text": null
  }
}
```

### C. SOP Step Progression (`SOP_STEP_PROGRESSION`)
Tracks dynamic checklist execution and drop-off.

```json
{
  "id": "evt_1724760000000_3",
  "conversationId": "projects/my-project/locations/us/conversations/conv-9921",
  "turnIndex": 2,
  "timestamp": "2026-08-27 12:40:00",
  "eventType": "SOP_STEP_PROGRESSION",
  "payload": {
    "sop_name": "Healthcare Prior Auth",
    "step_id": "step_verify",
    "step_name": "Verify Member & Plan",
    "state": "COMPLETED",
    "duration_ms": 1450
  }
}
```

### D. Reactive Copilot Inquiry (`REACTIVE_INQUIRY`)
Tracks ad-hoc advocate questions, latency, and knowledge fallback states.

```json
{
  "id": "evt_1724760000000_4",
  "conversationId": "projects/my-project/locations/us/conversations/conv-9921",
  "turnIndex": 6,
  "timestamp": "2026-08-27 12:48:05",
  "eventType": "REACTIVE_INQUIRY",
  "payload": {
    "query": "Does Plan Option Gold cover MRI out of network?",
    "category": "POLICY_COVERAGE",
    "tokens": 380,
    "latency_ms": 640,
    "was_fallback": false
  }
}
```

---

## 3. Real-Time KPI Summary Endpoint (`GET /analytics/summary`)

Returns aggregated key performance indicators for executive dashboards:

```json
{
  "totalInteractions": 142,
  "totalSopStepsExecuted": 88,
  "totalGatesEvaluated": 24,
  "gateApprovalRatePct": 91.7,
  "totalInquiries": 54,
  "averageCopilotLatencyMs": 680,
  "suggestionAdoptionRatePct": 87.5,
  "feedbackBreakdown": {
    "HELPFUL": 35,
    "CLICKED_AND_COPIED": 42,
    "UNHELPFUL": 6,
    "DISMISSED": 5
  },
  "topInquiryCategories": {
    "POLICY_COVERAGE": 28,
    "PRIOR_AUTH_GUIDELINES": 16,
    "FORM_LOOKUP": 10
  }
}
```

---

## 4. Firestore Integration Recipe (Cloud Run Deployments)

For serverless deployments on Google Cloud Run, persist events into Google Cloud Firestore:

```python
from google.cloud import firestore

db = firestore.AsyncClient()

async def record_firestore_telemetry(event_data: dict):
    doc_ref = db.collection("companion_telemetry").document(event_data["id"])
    await doc_ref.set(event_data)
```

---

## Related

- [overview.md](overview.md) — Runtime overview.
- [wire-protocol.md](wire-protocol.md) — Event payload schemas.
- [observability-and-telemetry.md](observability-and-telemetry.md) — Token budgets and BigQuery export.
- [product-gap-analysis.md](product-gap-analysis.md) — Proposed API features for Google CES.
