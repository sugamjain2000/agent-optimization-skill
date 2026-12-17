# Companion Agent Authoring Guide & Anti-Patterns

This guide provides concrete engineering rules for partitioning instructions across `overarchingGuidance` (500-token cap), `guidanceInstructions` (20,000-token cap), and `contextReferences` (`<call_context>`) so your Companion Agent reliably executes tools, retrieves knowledge articles, and formats agent coaching cards without hitting token limits or conflicting with the platform's base system prompts.

---

## 1. Partitioning the Three Configuration Surfaces

Never treat `overarchingGuidance` as a catch-all system prompt. Divide your rules strictly across three surfaces:

### Surface A: `overarchingGuidance` (500-Token Cap)
**Use ONLY for unconditional global invariants that apply to every single turn:**
- **Card Voice & Structural Format**: Second-person imperative coaching for `suggestedAction` (`"Check..."`, `"Explain..."`), two-part structure (situational summary + next action/why), first-person natural customer dialogue for `suggestedReply`, and suppression of internal tool names or article IDs.
- **Global Domain Glossary & Product Hierarchy**: High-level domain disambiguation (e.g., `CYC`/`CCPlus` vs. `WEX`/`Health Advantage`; employer-group plan rules supersede general SOPs).
- **Global Source-Fidelity & Conditional Grounding**: Preserving prerequisites/exceptions from retrieved sources and stating unverified rules conditionally (`"If your plan includes..."`).
- **Global Anti-Hallucination Invariants**: Never fabricate balances, decline reasons, fraud flags, delivery dates, or claim decisions.

### Surface B: `guidanceInstructions[]` (20,000-Token Budget)
**Use for all conditional situation matching, sequential workflows, and tool/search invocation:**
- **Scenario Matching (`condition`)**: Specific customer situations (`Card Decline: Initial Assessment`, `Payment Card Guidance`, `Review Claim Documentation`).
- **Sequential Actions (`actions[]`)**: Step-by-step coaching instructions for that scenario.
- **Explicit Tool & Search Bindings (`{@TOOL: ...}`)**: Every tool call—including policy search tools (`operating_procedures_search`, `optum_financial_policy_search`) and state-modifying actions (`create_follow_up_case`, `order_new_card`)—must be bound inside the relevant step's `description` using `{@TOOL: projects/.../locations/.../apps/.../tools/...}`.

### Surface C: Runtime `contextReferences` (`<call_context>`)
**Use for call-bound session metadata passed on `AnalyzeContent`:**
- Active caller record identifiers (`member_id`: `"DR45167"`, `member_name`: `"Dana Rivera"`).
- Session-level verification status (`identity_verified`: `"false"`).
- Channel or IVR routing attributes.

---

## 2. How `{@TOOL: ...}` Bindings Govern Tool & Search/RAG Invocation

### Rule 1: Plain-Text Tool Names Do Not Trigger Proactive Tool Calls
In `InstructionAgent`, the model is explicitly instructed:
> *"If no instruction is applicable to the current situation, do NOT invoke any tools... If an available tool corresponds to the next sequential action, and ALL prerequisite criteria below are met, invoke the tool to execute the action. Tool bindings (`{@TOOL:<tool_name>}`) define automation capability."*

Writing `"Use optum_financial_policy_search for product rules"` in `overarchingGuidance` will **not** cause the model to call that search tool unless an active `guidanceInstruction` matches and binds `{@TOOL: .../optum_financial_policy_search}` in its `actions[]`.

### Rule 2: Broad `guidanceInstructions` Cancel Fallback RAG Unless You Bind Your Search Tool
Remember the runtime cancellation rule:
- Whenever **any** `guidanceInstruction` condition matches and emits a guidance card, the orchestrator **cancels the fallback `KnowledgeAgent` (general RAG) fiber**.
- **Consequence**: If you create a broad instruction such as `Payment Card Guidance` (`condition: "The member asks an explicit question about a payment-card rule or purchase procedure"`), general fallback RAG is killed whenever a payment-card question is asked.
- **Fix**: You **must** bind your search tool directly inside `Payment Card Guidance`'s `actions[]`:
  ```yaml
  - displayName: Payment Card Guidance
    condition: The member asks an explicit question about a payment-card rule or purchase procedure.
    actions:
    - description: >-
        Search the applicable payment-card policy using
        {@TOOL: projects/losoya-demo-1/locations/us/apps/aa-companion-voice-tools/tools/optum_financial_policy_search}
        and answer the member's question conditionally based on the retrieved source.
  ```

---

## 3. Four Production Anti-Patterns (And How to Fix Them)

### Anti-Pattern 1: Putting `"synthetic caller"` or Fixed Member IDs in `overarchingGuidance`
- **Bad Pattern**:
  > `"This pilot serves one synthetic caller, Dana Rivera, member DR45167 — get_member_context returns her record without an ID... She is still unverified."`
- **Why It Fails**:
  The base system prompt (`## Tool Usage -> Argument Integrity & Anti-Hallucination`) explicitly commands:
  > *"NEVER invoke tools with empty strings, null, or **dummy/synthetic/probing values**... Tools must ONLY be invoked with genuine values explicitly provided in the transcript or context."*
  Using the word `"synthetic"` and telling the model to pass `DR45167` for an `"unverified"` caller triggers the system prompt's negative few-shot training against synthetic parameters, causing intermittent tool refusal.
- **Fix**: Remove caller IDs and the word `"synthetic"` from `overarchingGuidance`. Pass `{"member_id": "DR45167", "caller_name": "Dana Rivera"}` in `contextReferences` (`<call_context>`), which the system prompt explicitly trusts as genuine session context.

### Anti-Pattern 2: Putting Search Tool Routing Rules in `overarchingGuidance`
- **Bad Pattern**:
  > `"Use operating_procedures_search for general assessment and documentation. Use optum_financial_policy_search for product rules, system navigation, card procedures, and claim requirements."`
- **Why It Fails**:
  Consumes ~50 tokens of your 500-token global budget and forces the model to disambiguate tools globally rather than at the step level.
- **Fix**: Move search tool selection into the specific `guidanceInstructions[].actions[]` where each search belongs (using your 20,000-token pool).

### Anti-Pattern 3: Steering Custom Workflow Tools (`start_workflow` / `advance_workflow`) from `overarchingGuidance`
- **Bad Pattern**:
  > `"Start the matching guided SOP without being asked — card-decline for a declined purchase... Advance each completed step with advance_workflow; close with complete_workflow."`
- **Why It Fails**:
  1. If you use **native `CompanionAgentWorkflowSpecs`**, workflow execution is handled by `WorkflowExecutionAgent` (which tracks graph state natively and does not call CES `start_workflow`/`advance_workflow` tools).
  2. If you use **CES tool-simulated workflows**, `InstructionAgent` will not call `start_workflow` unless an instruction condition matches and binds `{@TOOL: .../start_workflow}`.
- **Fix**: Either attach native workflows via `companionAgentWorkflowSpecs` with `proactive_enabled: true`, or create a dedicated `guidanceInstruction` for each SOP whose `actions[]` bind `{@TOOL: .../start_workflow}` and `{@TOOL: .../advance_workflow}`.

### Anti-Pattern 4: Telegraphic Compression to Beat the 500-Token Limit
- **Bad Pattern**: Cramming 6 different operational domains into fragmented clauses (`"Initial clarification need not search. Drafts and recommendations are not completed actions."`).
- **Fix**: Keep `overarchingGuidance` under **200 tokens** focused strictly on Card Voice & Source Fidelity, and expand operational procedures in clear, natural prose inside `guidanceInstructions[]`.

---

## 4. Production Refactoring Example: Optum Financial Voice Pilot

### Before (`overarchingGuidance` at ~495 Tokens — Hitting Cap & Triggering Refusals)

```yaml
      overarchingGuidance: |
        Write the agent-facing card body (suggestedAction) as a short situational explanation then the next useful action: describe what the member has presented, then the next step and why. Address the agent directly; never refer to 'the agent' or 'the human agent' in the third person. Vary wording naturally; do not open every card with "Explain" or "Ask" or follow a fixed script. Write suggestedReply to the member, answering their question naturally. Keep tool names out of both.
        Preserve source prerequisites, exceptions, and product scope in guidance and replies. Keep conditions attached to claims. When applicability is unknown, explain the rule conditionally or ask; do not generalize limited claims. Check source passages; look up missing qualifications or state the gap.
        Use operating_procedures_search for general assessment and documentation. Use optum_financial_policy_search for product rules, system navigation, card procedures, and claim requirements. Natural questions need no article ID. Customer product/group rules govern over general SOPs. Preserve CYC/CCPlus vs WEX/Health Advantage distinctions. Cite actual sources for policy claims. Initial clarification need not search.
        This pilot serves one synthetic caller, Dana Rivera, member DR45167 — get_member_context returns her record without an ID and order_new_card previews need agent approval; describe only what tools return. She is still unverified — the fixed caller is not identity verification. Reuse transcript details; never re-ask known time, location, or message. create_follow_up_case needs agent approval of subject and description; do not search for duplicates or merge cases. Distinct card endings or account references are distinct records. Distinguish reported from verified facts. Do not invent causes, balances, fraud, eligibility, deadlines, delivery, restoration, or claim decisions. When evidence is missing, name a supported next check.
        Start the matching guided SOP without being asked — card-decline for a declined purchase, claim-documentation for missing claim documents, suspension-reinstatement for a suspended card; member and session attach automatically. Advance each completed step with advance_workflow; close with complete_workflow and an outcome note. Use the transcript for recaps. Drafts and recommendations are not completed actions; claim execution only with authorized-system confirmation. Answer private questions directly.
```

### After (`overarchingGuidance` at 168 Tokens + Proper `guidanceInstructions` & `contextReferences`)

#### 1. Clean `overarchingGuidance` (168 Tokens — 66% Under Cap)
```yaml
      overarchingGuidance: |
        CARD VOICE & FORMAT:
        - Write suggestedAction directly to the human agent in second person ("Check...", "Explain..."). Never refer to "the agent" in the third person or start every card with the same verb.
        - Structure suggestedAction in two parts: (1) concise summary of the situation presented by the member, then (2) the immediate next step and why.
        - Write suggestedReply in natural first-person dialogue addressed to the member. Never leak internal tool names, parameter keys, or article IDs in suggestedAction or suggestedReply.

        SOURCE FIDELITY & GROUNDING:
        - Preserve all source prerequisites, exceptions, and product scope (distinguish CYC/CCPlus vs. WEX/Health Advantage; employer-group rules govern over general SOPs).
        - When eligibility or applicability is unverified, state the policy conditionally ("If your plan includes...") rather than as a guaranteed outcome. Cite the retrieved source title.
        - Never invent balances, decline causes, fraud flags, delivery dates, or claim decisions. Use member details provided in <call_context> for read-only lookups, but require explicit transcript confirmation before treating caller identity or state-modifying approvals as verified.
```

#### 2. Runtime `contextReferences` Passed on `AnalyzeContent` (`<call_context>`)
```json
{
  "member_id": "DR45167",
  "member_name": "Dana Rivera",
  "verification_status": "UNVERIFIED_SESSION_CONTEXT_ONLY"
}
```

#### 3. Tool-Bound `guidanceInstructions[]` (Using the 20,000-Token Pool)
```yaml
      guidanceInstructions:
      - displayName: 'Card Decline: Initial Assessment'
        displayDetails: Clarify the missing details of a generic card decline and check member context.
        condition: >-
          The member reports a generic card decline and has not asked an explicit question about a payment-card rule or procedure.
        actions:
        - description: >-
            Retrieve the member's card and decline context using
            {@TOOL: projects/losoya-demo-1/locations/us/apps/aa-companion-voice-tools/tools/get_member_context}
            and search general assessment procedures using
            {@TOOL: projects/losoya-demo-1/locations/us/apps/aa-companion-voice-tools/tools/operating_procedures_search}.
        - description: >-
            Describe the reported decline and ask only for missing time or exact merchant message without repeating details already in the transcript.

      - displayName: Payment Card Guidance
        displayDetails: Answer the member's payment-card question using the applicable customer policy article.
        condition: >-
          The member asks an explicit question about a payment-card rule or purchase procedure, including within a decline report.
        actions:
        - description: >-
            Search the applicable customer payment-card policy using
            {@TOOL: projects/losoya-demo-1/locations/us/apps/aa-companion-voice-tools/tools/optum_financial_policy_search}.
            Carry the source's prerequisites and exceptions into both suggestedAction and suggestedReply, and state rules conditionally when plan eligibility is unverified.
```

---

## 5. The Use-Case Table Pattern: Mapping Requirements to `guidanceInstructions` + Targeted RAG

If you have a set of known product requirements or call scenarios (e.g., 8–15 core use cases), **you should map each requirement to its own `guidanceInstruction` entry** inside the 20,000-token pool.

### How the Two-Tier RAG + Tool Architecture Works

When you structure your `guidanceInstructions[]` as a table of specific use cases, you unlock a **Two-Tier Retrieval & Orchestration Model**:

1. **Tier 1: Known Use Cases (`InstructionAgent` — 20,000-Token Budget)**
   - When a caller's utterance matches one of your 8–15 defined `condition` blocks, `InstructionAgent` takes ownership of the turn (and cancels the unguided fallback `KnowledgeAgent`).
   - Inside that specific instruction's `actions[]`, you bind the **exact search tool** (`{@TOOL: .../optum_financial_policy_search}` or `{@TOOL: .../operating_procedures_search}`) and/or **transactional tool** (`{@TOOL: .../get_member_context}`, `{@TOOL: .../order_new_card}`) required for that use case.
   - Because each instruction is scoped to one scenario, you have ample room (~1,000–2,000 tokens per instruction if needed!) to write detailed domain rules, product distinctions (`CYC`/`CCPlus` vs. `WEX`/`Health Advantage`), and conditional formatting instructions without touching the global 500-token `overarchingGuidance`.

2. **Tier 2: Unanticipated / Long-Tail Questions (`KnowledgeAgent` — Automatic Fallback RAG)**
   - If a customer asks a question outside your 8–15 known scenarios, **none** of your `guidanceInstructions` conditions match.
   - Because `InstructionAgent` finds zero applicable instructions, it emits nothing and **does not cancel Fiber 3 (`KnowledgeAgent`)**.
   - The fallback `KnowledgeAgent` (`dataStoreAgent`) automatically steps in, queries your knowledge base against the raw conversation transcript, and surfaces a grounded knowledge card.

### Blueprint: 8-Requirement Mapping Table for Optum Financial Voice Pilot

Below is how an 8-requirement specification maps directly into `guidanceInstructions[]` so every known scenario gets targeted tool calls + targeted RAG, while `overarchingGuidance` stays under 170 tokens:

| Req # | Requirement / Scenario (`displayName`) | Trigger Condition (`condition`) | Bound Tool(s) in `actions[0]` (`{@TOOL: ...}`) | Targeted RAG & Coaching Instructions in `actions[1..]` |
| :--- | :--- | :--- | :--- | :--- |
| **1** | **Card Decline: Initial Assessment** | Member reports a generic card decline without asking a specific policy rule question or reporting fraud/suspension. | `get_member_context`<br>`operating_procedures_search` | Check recorded decline reason in member context before explaining cause. Ask only for missing time or merchant message. |
| **2** | **Payment Card Policy Guidance** | Member asks an explicit question about a payment-card rule, eligible expense, or purchase procedure. | `optum_financial_policy_search` | Retrieve customer policy article. Preserve CYC/CCPlus vs. WEX/Health Advantage rules; state eligibility conditionally if unverified. |
| **3** | **Card Activation, Replacement & Delivery** | Member asks about activating, replacing, or tracking delivery of a payment card. | `get_member_context`<br>`order_new_card` (if replacement requested) | Check card/order status first. Only invoke `order_new_card` preview when replacement is requested; require explicit agent approval. |
| **4** | **Balances & Available Funds** | Member asks about balance labels, balance discrepancies, or pending vs. posted transactions. | `get_member_context`<br>`optum_financial_policy_search` | Compare reported figures against member context. Explain pending holds vs. posted debits without inventing settlement dates. |
| **5** | **Missing or Pending Contribution** | Member asks about an expected, missing, or pending payroll/employer contribution or deposit. | `get_member_context`<br>`operating_procedures_search` | Distinguish payroll deduction timing from account posting. Identify next verification step without promising deposit availability date. |
| **6** | **Claim Documentation & Substantiation** | Member asks about a claim document request, receipt substantiation, or returned claim submission. | `operating_procedures_search`<br>`optum_financial_policy_search` | Retrieve substantiation requirements. Explain exact missing fields/receipt criteria; never infer approval or adjudication outcome. |
| **7** | **Restricted Card / Fraud Verification** | Member reports `Authorization Prohibited`, `PI Authorization Prohibited`, or an issuer fraud alert. | `get_member_context`<br>`operating_procedures_search` | Look up exact restriction code in SOPs. Explain authorized verification and human-review path without declaring fraud or promising restoration. |
| **8** | **Follow-Up Support Case Creation** | Issue remains unresolved and member requests escalation, or agent needs to log a follow-up ticket. | `create_follow_up_case` | Draft concise subject and supported description for agent review. Require agent approval before execution; report synthetic case ID only. |
| **Fallback** | **Long-Tail / Unlisted Inquiries** | *(Zero `guidanceInstructions` match)* | *Handled automatically by `KnowledgeAgent` (`dataStoreAgent`)* | `InstructionAgent` yields; fallback `KnowledgeAgent` runs general RAG over the knowledge corpus and emits a grounded answer card. |

---

## 6. Generalized Workflow & SOP Step Gate Design (`sops.json` & Condition Scoping)

When authoring guided SOP workflows inside a Demo Cartridge (`03-build/live-companion/configure/tools-app/fixtures/sops.json` and `companion-agent-v1.yaml`), enforce these three mechanical rules so steps never stall on `Collecting...` and guidance rules never misfire on tool JSON payloads:

### Rule 1: Every `required_variables` Gate Must Exist in Call Context or Spoken Dialogue
- **The Failure Mode**: If an SOP step requires a variable that does not exist in the member's datastore record or cannot exist until after the call ends, Companion's `advance_workflow` tool call can never supply a grounded value and the Google UIM stepper hangs indefinitely on `Collecting...`.
- **Examples**:
  - **Real-time POS card decline (`card-decline` step `ws_2`)**: A point-of-sale debit card decline does not create a claim record (`claims: []`). Never require `["claim_number"]` on a card decline step — gate on `["decline_reason"]` instead.
  - **Post-call document upload (`claim-documentation` step `cd_3`)**: A resubmission confirmation/reference cannot exist until the member uploads documentation after the call. Never require `["resubmission_ref"]` during the call.
  - **Pre-adjudication claim inquiries (`claim-documentation` step `cd_1`)**: Claims in `"Documentation requested"` status have no rejection reason yet. Use `["document_request_reason"]` rather than `["rejection_reason"]`.

### Rule 2: Use `required_variables: []` for Agent-Delivery Steps
- When an SOP step is purely an instruction for the human agent to communicate a policy, channel, or balance explanation to the caller (e.g., *"State the submission channel"* or *"Explain available balance and pending contribution"*), set `required_variables: []`.
- Never invent a synthetic echo variable (like `reinstatement_route` or `submission_channel_stated`) just to give a step a variable gate.

### Rule 3: Scope `condition:` Rules Explicitly to the Latest Spoken Utterance
- Live Dialogflow Companion evaluates every instruction's `condition:` against the **entire session context**, including JSON payloads returned by read tools (`get_member_context`).
- If a member record contains `"pending_contribution": {"amount": 250.00}` and a rule's `condition:` says *"The member asks about a pending contribution"*, the evaluator can match the field inside the `get_member_context` tool output on an unrelated turn.
- **Always write `condition:` as**:
  > *"The member's latest spoken utterance explicitly asks about [topic]... Never trigger this guidance merely because [field] appears inside `get_member_context` or other tool response data."*

### Rule 4: The 2-Step Multi-Variable SOP Pattern (Auth Gate + Auto-Close)
- For customer-facing voice and chat pilots, the cleanest UIM workflow stepper structure is a **2-step multi-variable SOP**:
  1. **Step 1 (`ws_1` — Member Authentication Gate):** Groups multiple identity variables on a single step (e.g., `["member_full_name", "date_of_birth", "zip_code"]`). As the caller provides identity fields across turns, partial `capture_workflow_step` calls persist the captured slots and immediately re-emit the UIM `workflowState` frame (`emit=changed`) so each slot fills in live on screen. Once all required identity slots are present, Step 1 completes and advances to Step 2.
  2. **Step 2 (`ws_2` — Transaction / Issue Details & Auto-Close):** Groups the domain variables on the second step (e.g., `["merchant_name", "purchase_amount", "decline_reason"]`). Because Step 2 is the final step (`next_index >= len(sop.steps)`), completing its variables automatically transitions the workflow run to `COMPLETED` and closes the UIM stepper without requiring a separate manual close step.
