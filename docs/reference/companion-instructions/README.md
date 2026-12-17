# Companion Agent Instructions, Token Budgets, and Runtime Architecture

This directory is the canonical reference for how Google Agent Assist **Companion Agents** construct prompts, enforce token limits, execute tools, and arbitrate between structured instructions (`guidanceInstructions`), global steering (`overarchingGuidance`), workflows (`companionAgentWorkflowSpecs`), and fallback knowledge retrieval (`dataStoreAgent`).

## Contents

- **[`README.md`](README.md)** — Central mental model: the 3 parallel execution fibers, the cancellation hierarchy between instructions and fallback RAG, and the token budget table.
- **[`system-prompts.md`](system-prompts.md)** — Verbatim base system prompts appended by the platform (`InstructionAgent` v2 and `WorkflowExecutionAgent`) and how API fields map into prompt XML slots.
- **[`authoring-best-practices.md`](authoring-best-practices.md)** — Concrete authoring rules: what belongs in the 500-token `overarchingGuidance` vs. the 20,000-token `guidanceInstructions` vs. runtime `contextReferences`, `{@TOOL: ...}` binding mechanics, and a before/after production refactor.

---

## The Central Mental Model: Three Parallel Fibers & One Cancellation Rule

When a conversation turn arrives (`CUSTOMER_MESSAGE` or `AGENT_MESSAGE`), the Companion runtime does **not** run a single monolithic LLM call. Instead, the `GuidanceAgent` orchestrator launches **three parallel fibers**:

```mermaid
flowchart TD
    Turn["Incoming Conversation Turn\n(CUSTOMER_MESSAGE / AGENT_MESSAGE)"] --> Orch["GuidanceAgent Orchestrator"]

    Orch -->|Fiber 1| WF["Workflow Fiber\n(WorkflowSelectionAgent / WorkflowExecutionAgent)"]
    Orch -->|Fiber 2| IA["Instruction Fiber\n(InstructionAgent)"]
    Orch -->|Fiber 3| KA["Fallback Knowledge Fiber\n(KnowledgeAgent / General RAG)"]

    WF --> WFOut["Native workflowState\n(Steps, Variables, Branches)"]
    IA --> Match{"Did ANY guidanceInstruction\ncondition match?"}

    Match -->|YES| Cancel["Cancels Fiber 3 (KnowledgeAgent)!\nEmits Instruction Guidance Card +\nExecutes Bound {@TOOL:...} Actions"]
    Match -->|NO| Fallback["Allows Fiber 3 (KnowledgeAgent)\nto emit General RAG Answer"]
```

### Why This Matters for Tool Calling & RAG

1. **`guidanceInstructions` (20,000-Token Budget) Drives Proactive Tool Execution**:
   - The `InstructionAgent` (Fiber 2) receives all configured function tools (OpenAPI tools, CES tools, and knowledge search tools).
   - Per its base system prompt, `InstructionAgent` **will not call any tool** unless at least one `guidanceInstruction` condition matches the current situation and the next sequential action binds that tool via `{@TOOL: ...}`.
   - Writing tool names in `overarchingGuidance` without a matching `guidanceInstruction` action binding will **not** trigger proactive tool execution.

2. **Matching Any `guidanceInstruction` Cancels General Fallback RAG (`KnowledgeAgent`)**:
   - Fiber 3 (`KnowledgeAgent`, which queries your general `dataStoreAgent`) runs in parallel with Fiber 2 (`InstructionAgent`).
   - **Cancellation Rule**: If `InstructionAgent` matches **any** `guidanceInstruction` and produces a valid guidance card, **the orchestrator immediately cancels Fiber 3 (`KnowledgeAgent`)**.
   - **Implication**: If you author broad `guidanceInstructions` (for example, a catch-all `Payment Card Guidance` instruction), general fallback RAG will never fire on those turns. To retrieve knowledge articles when an instruction matches, **you must bind your search tool (`{@TOOL: .../policy_search}`) directly inside that instruction's `actions[]` list**.

---

## Token Budgets & Validation Limits

The Companion Agent validator enforces SentencePiece token limits across `GuidanceSkillConfig` fields before persisting a resource:

| API Field | Prompt XML Slot | Default Token Cap | Quota Override Support | Primary Responsibility |
| :--- | :--- | :--- | :--- | :--- |
| `guidanceSkillConfig.overarchingGuidance` | `<overarching_guidance>` | **500 tokens** | Yes (per-project override) | Unconditional card voice/format rules, source-attribution rules, domain glossary, global compliance guardrails. |
| `guidanceSkillConfig.guidanceInstructions[]` | `<instructions>` | **20,000 tokens** (combined) | Yes (per-project override) | Conditional situation matching (`condition`), sequential coaching steps (`actions[]`), and explicit tool bindings (`{@TOOL: ...}`). |
| `AnalyzeContentRequest.contextReferences` | `<call_context>` | Runtime context budget (typically **4,000+ tokens**) | Configurable per project | Call-specific session metadata (active member ID, caller name, account tier, verification status). |
| `companionAgentWorkflowSpecs[]` | Separate `WorkflowExecutionAgent` prompt | Managed per workflow version | N/A | Deterministic multi-step SOP graph, variable collection (`stepVariables`), and conditional branching. |
