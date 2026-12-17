# Post-call Firestore call archive and Gemini QA judge

**Status:** complete · **Owner:** Bobby · **From:** [roadmap entry](../roadmap/post-call-firestore-and-llm-judge.md)

---

## Definition of done

- **Kind of work:** Post-call archive and async Gemini evaluation in `middleware/gateway/src/companion_gateway/judge/` (~250 lines total), backed by the existing `DocumentBackend` (`InMemoryDocumentBackend` / `FirestoreDocumentBackend`) in `runtime/documents.py`. Leaves `uim/` and `middleware/client/` untouched.
- **Moves:** Delivers `61-post-call-firestore-bundle` and `62-post-call-gemini-judge` in [requirements.md](../deliverable/requirements.md).
- **Checks:** `make check LANES=all`. Runtime stage: local (`make check LANES=all`).
- **Proof types the rows may claim:** Code.
- **Not verified here:** Live Vertex AI Gemini billing/quota in a customer GCP project.
- **Verify scripts:** None.

---

## Summary

Provide a clean, ~250-line post-call Firestore archive and automated Gemini QA Judge for customer leave-behind deployments without re-introducing live event-shredding complexity. When a call transitions to `ended`, the gateway writes one consolidated `CompletedCallBundle` document (`calls/{call_id}`) through `runtime/documents.py` (`DocumentBackend`) containing the call's final `transcript[]`, surfaced `companion_guidances[]` (with `tool_calls[]` and `citations[]`), generated `summary`, and tester `feedback`. An asynchronous background task (`judge/evaluator.py`) then passes that single JSON bundle to Vertex AI Gemini (`gemini-3.8-flash` on `location="global"` with structured Pydantic `response_schema=CallEvaluation`) and persists `calls/{call_id}.evaluation`.

**Why now:** The Firestore archive + LLM QA Judge is one of the highest-value leave-behind features for customer POVs, and running it strictly at `on_call_ended` over a single consolidated call document gives us 100% of the capability in ~250 lines instead of 1,858 lines.

---

## Assumptions

1. **`runtime/documents.py` (`DocumentBackend`) is already present** — Verified in `middleware/gateway/src/companion_gateway/runtime/documents.py` (`InMemoryDocumentBackend` and `FirestoreDocumentBackend` both implement `get`/`set`/`list`).
2. **Post-call evaluation needs no real-time event shredding** — The completed call's transcript, surfaced guidance cards, tool calls, and summary are already in memory when `end_call` completes.

---

## Requirements

- `61-post-call-firestore-bundle` — [requirements › Later](../deliverable/requirements.md#later)
- `62-post-call-gemini-judge` — [requirements › Later](../deliverable/requirements.md#later)

### Not in this change

- **Real-time mid-call judge streaming** — The judge runs once per completed call (`on_call_ended`), keeping the live audio/UIM path completely untouched.
- **Hardcoded customer rubrics** — Customer-specific criteria come from the active Demo Cartridge metadata (`demo.toml` / rubric prompt) with a default universal Agent Assist rubric.

---

## Architecture and data flow

### Components

```text
Call ends (end_call / CONVERSATION_FINISHED)
   │
   ▼
judge/archive.py (~90 lines)
   └─ Writes one CompletedCallBundle to DocumentBackend ("calls/{call_id}")
      (transcript[], companion_guidances[], tool_calls[], summary, feedback)
   │
   ▼  (async background task when JUDGE_ENABLED=true)
judge/evaluator.py (~160 lines)
   ├─ Calls Vertex AI gemini-3.8-flash (location="global") with response_schema=CallEvaluation
   └─ Updates DocumentBackend ("calls/{call_id}.evaluation")
   │
   ▼
GET /api/v1/calls & GET /api/v1/calls/{call_id}
   └─ Returns archived calls + Gemini QA evaluation scorecard for leave-behind review / export
```

### Schemas (`judge/models.py`)

- **`CompletedCallBundle`**: `call_id`, `started_at`, `ended_at`, `modality`, `seating`, `transcript: list[TranscriptTurn]`, `companion_guidances: list[dict]`, `summary: dict | None`, `feedback: list[dict]`, `evaluation: CallEvaluation | None`.
- **`CallEvaluation`**: `overall_score: int` (1–5), `guidance_relevance_score: int`, `grounding_faithfulness_score: int`, `tool_accuracy_score: int`, `passed: bool`, `summary_rationale: str`, `findings: list[JudgeFinding]`.

---

## Invariants

1. **Zero coupling to live UIM or React rendering** — If `judge/evaluator.py` is disabled or fails, live calls, UIM rendering, and call termination succeed unaffected.
2. **Single document per call in `DocumentBackend`** — Works identically against `InMemoryDocumentBackend` in tests/local dev and `FirestoreDocumentBackend` in Cloud Run leave-behind deployments.
3. **Total judge package stays under 300 lines** — Uses standard `google-genai` structured output (`response_schema=CallEvaluation`) rather than custom HTTP pooling or regex parsers.

---

## Verification

| Req | Design mapping | Check |
|---|---|---|
| `61-post-call-firestore-bundle` | `judge/archive.py` writes `CompletedCallBundle` on call end | `cd middleware/gateway && uv run --frozen pytest -q tests/test_post_call_judge.py` |
| `62-post-call-gemini-judge` | `judge/evaluator.py` structured `CallEvaluation` persistence + `/api/v1/calls` | `cd middleware/gateway && uv run --frozen pytest -q tests/test_post_call_judge.py` |

Run before candidate review:

```bash
make check LANES=all
```

### Deviations

| Assumption or design point | What turned out true | What was done | Disposition |
|---|---|---|---|
