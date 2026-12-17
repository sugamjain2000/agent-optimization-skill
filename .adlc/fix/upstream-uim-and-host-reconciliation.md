# Upstream Reconciliation Brief: Mechanical UIM, Host Boundary, SOP & Companion Fixes

**Source:** Live voice & Playwright E2E verification on `aa-companion-voice-pilot` (`2093eb5` / Companion `v29` / Cloud Run `aa-companion-voice-pilot-00064-kdl`)
**Date:** 2026-09-18
**Target Repository:** `agent-assist-demo-console`

---

## 1. Host Container Boundary: "UIM or React — Never Both"

### Root Cause
Google's `<agent-assist-companion-agent>` web component (`v1/companion_agent.js`) natively renders its own segmented top navigation header:
- `Your assistant`
- `Summary`
- `Tool history`
- Settings gear menu (`Text Size`, `Theme`, etc.)

When a host React shell mounts `<agent-assist-companion-agent>` inside a right-hand wrapper that also renders a React tab header (`Companion Workspace | Agent Assist | Summary | Tool History`), the agent sees two competing navigation bars stacked vertically.

### Upstream Action Required
- Wherever the console renders the right-hand Companion workspace (`AgentCockpit` / `CompanionPanel`), check the active UI surface mode (`companionUi === "uim"` vs. `"react"`).
- **When `companionUi === "uim"`**: Render `<agent-assist-companion-agent>` directly inside the full-height flex container (`flex-1 flex flex-col min-h-0`) with **zero outer React tab bars or header chrome**.
- **When `companionUi === "react"`**: Render the React tab bar + custom React cards/steppers.

---

## 2. Shared UIM Wire Sanitizer (`middleware/gateway/src/companion_gateway/uim/sanitize.py`)

The unified zero-dependency Python sanitizer has already been mirrored to:
`middleware/gateway/src/companion_gateway/uim/sanitize.py`

It enforces five reverse-engineered `v1/companion_agent.js` invariants:
1. **`UIM-80` (`tU()` Tool History & HITL Display Name)**:
   - `tU()` evaluates `let q = e.toolCallInfo?.toolCall, j = q?.toolDisplayName ?? "Unnamed Tool"`.
   - `_ensure_tool_call_display_name(tc)` sets `toolDisplayName` on **both** the outer wrapper and `tc["toolCallInfo"]["toolCall"]["toolDisplayName"]`.
2. **`xz() = tH() || Ll()` Workflow vs. Guidance Separation**:
   - In `v1/companion_agent.js`, `xz()` checks `tH()` (`suggestedWorkflows` / `workflowState`) before `Ll()` (`guidances` / `reactiveResponse` / `toolCalls`).
   - Any coaching, reactive, or HITL frame that carries a non-empty `suggestedWorkflows` list causes `tH()` to return `true`, hiding/wiping all guidance cards and reactive answers.
   - `sanitize_uim_envelope()` strips `suggestedWorkflows` on frames where `active_workflows == 0` and ensures workflow-bearing frames isolate the workflow update with unique `answerRecord` IDs per step transition (`ar-wf-{id}-{state}-{activeStep}`).
3. **`UIM-26` Blank Card Prevention (2-Pass Live Companion Frames)**:
   - Live Dialogflow Companion emits a 2-pass sequence whenever a guidance rule invokes a tool: Pass 1 carries `guidances: [{title: "Agent Assist guidance", suggestedAction: null, suggestedReply: null, toolCalls: [...]}]` and Pass 2 carries the populated coaching card.
   - `_prune_empty_guidances()` drops completed-tool-only guidance items whose `suggestedAction` and `suggestedReply` are both empty while hoisting their completed tool calls so Tool History still records them.
   - Pending HITL confirmation gates (`NEEDS_CONFIRMATION` / `CONFIRMATION_REQUIRED`) are preserved and given fallback `suggestedAction` text (`"Review and confirm the requested tool action."`).
4. **`UIM-69` Coaching Card Deduplication Across Follow-Up Turns**:
   - Live Dialogflow Companion re-evaluates condition rules on every customer utterance and re-emits already-displayed coaching cards.
   - `_prune_empty_guidances()` tracks `seen_guidance_sigs` per conversation and drops redundant duplicate coaching cards on follow-up turns.
5. **KB Citation Pill Flattening**:
   - `_normalize_reactive_response()` maps nested `supportingContent` / `answerSources` into flat `sources: [{title, uri, snippet}]` so UIM renders clickable source pills under reactive answers.

---

## 3. Domain, Datastore & SOP Variable Alignment (`sop_definitions.json`)

An exhaustive audit comparing the customer knowledge base, customer policy documents, synthetic member records (`scenario_catalog.json` / `synthetic_directory.json`), and SOP step definitions uncovered **5 impossible/mismatched SOP variable gates**:

| Workflow (`workflow_ref`) | Step (`step_ref`) | Previous (Broken) Definition | Root Cause in Domain / Datastore | Fixed Definition |
|---|---|---|---|---|
| `card-decline` | `ws_2` | `step_title: "Record the substantiation claim reference"`<br>`required_variables: ["claim_number"]` | A real-time POS debit card decline (`latest_decline`) never generates a claim number (`claims: []`). Asking for `claim_number` leaves `ws_2` permanently stuck on `Collecting...`. | `step_title: "Record the decline reason and next action"`<br>`required_variables: ["decline_reason"]` |
| `claim-documentation` | `cd_1` | `step_title: "Identify the rejection reason"`<br>`required_variables: ["rejection_reason"]` | In customer policy & member records (e.g., `CLM-44102`), claims are often in `"Documentation requested"` status with zero `rejection_reason`. | `step_title: "Identify the documentation request or rejection reason"`<br>`required_variables: ["document_request_reason"]` |
| `claim-documentation` | `cd_3` | `step_title: "Provide the member with a resubmission reference"`<br>`required_variables: ["resubmission_ref"]` | A resubmission confirmation/reference cannot exist until the member uploads documentation after the call. | `step_title: "State the submission channel"`<br>`required_variables: []` |
| `suspension-reinstatement` | `sr_2` | `step_title: "Identify the claim reference and required documentation"`<br>`required_variables: ["claim_reference", "required_document"]` | Suspended member records (`TB90123`, `NO88219`) have no `claim_reference` field on unsubstantiated card swipes. | `step_title: "Identify the affected claim details and required documentation"`<br>`required_variables: ["affected_claim_details", "required_document"]` |
| `suspension-reinstatement` | `sr_3` | `required_variables: ["reinstatement_route"]` | Asking the model to echo a static policy instruction as a required variable caused unnecessary gate blocks. | `required_variables: []` |

---

## 4. Companion Agent YAML Prompt Fixes (`companion.yaml`)

1. **Scope `condition:` Rules to Spoken Utterance Only**:
   - Live Dialogflow Companion evaluates `condition:` against the entire conversation context including tool call JSON responses (`get_member_context`).
   - Because Dana Rivera's `get_member_context` JSON contains `"pending_contribution": {"amount": 250.00}`, the rule `Investigate a Missing or Pending Contribution` fired prematurely on card-decline turns before the member ever mentioned a deposit.
   - **Fix**: Explicitly state in `condition:` that the rule only triggers when *"The member's latest spoken utterance explicitly asks about..."* and *"never trigger this guidance merely because a pending contribution appears inside `get_member_context` or other tool response data."*
2. **Remove Hardcoded Persona Numbers from Global `actions:`**:
   - Remove hardcoded Dana Rivera literals (`$112.00 at Greenway Pharmacy`, `$83.14 on active card ending in 4821`, `$250.00`) from `Card Decline: Initial Assessment` and `Investigate a Missing or Pending Contribution` action descriptions so the agent grounds dynamically in `get_member_context` for any caller (`MR30218`, `TB90123`, `NO88219`, etc.).
