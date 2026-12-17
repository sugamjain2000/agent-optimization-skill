# Post-call Firestore call archive and Gemini QA judge

We want to retain Firestore call durability and the automated LLM QA judge for customer leave-behind engagements — without bringing back the 1,858-line event-shredding judge machinery or coupling the live UI path (`uim/` or `companion-kit`) to judge storage schemas.

## Core insight

An LLM QA judge only runs **after a call ends (`on_call_ended`)**. It does not need real-time event shredding during the call. By assembling **one self-contained Firestore document per completed call** (`calls/{call_id}` via our existing `runtime/documents.py` `DocumentBackend`) containing the final `transcript[]`, the surfaced `companion_guidances[]` + `tool_calls[]`, the `summary`, and tester `feedback`, a single ~150-line `post_call_judge.py` module using `google-genai` structured outputs (`response_schema=CallEvaluation`) can grade the call asynchronously and write `calls/{call_id}.evaluation` back to Firestore.

## Known constraints

- **Zero live-path coupling:** The live call path (`uim/` and `kit/`) never blocks on or formats events for the judge.
- **Reuse existing `DocumentBackend` (`runtime/documents.py`):** Works in-memory for local dev/CI and persists to Firestore when `COMPANION_STORAGE_BACKEND=firestore` is set for a customer leave-behind.
- **Cartridge-driven rubric, not hardcoded customer rules:** The judge reads the active Demo Cartridge's expected outcomes (or falls back to a universal Agent Assist rubric: guidance relevance, grounding faithfulness, tool accuracy, and latency) instead of hardcoding Optum rules.
