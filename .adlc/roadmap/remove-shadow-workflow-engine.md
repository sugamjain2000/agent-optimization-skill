# Remove custom shadow workflow state machine

After extensive live E2E testing in `aa-companion-voice-pilot` against Google UI Modules (`<google-agent-assist-companion>`), we decided to retire all custom shadow workflow state machine code (`sops.json`, `start_workflow` / `advance_workflow` / `complete_workflow` OpenAPI tools, `uim/workflows.py` `workflowState` + `suggestedWorkflows` synthesis, `inject_active_workflow_guidances`, and `:analyzeContent` stepper button click interception in `uim/proxy.py`).

Maintaining a shadow state machine in Python middleware to synthesize fake `workflowState` protobuf-JSON payloads and fight UIM's `xz() = tH() || Ll()` preemption rules is fragile and goes against the engineering ethos of keeping our reference repositories and middlewares focused on real Google Cloud platform contracts rather than building shadow product extensions.

## Known constraints

- **Hold execution until `aa-companion-voice-pilot` settles:** Complete the workflow removal in `aa-companion-voice-pilot` first, then mirror the exact boundary in `agent-assist-demo-console`.
- **Preserve real UIM payload hygiene (`sanitize_companion_payload`):** Keep the ~210 lines of `uim/sanitize.py` that strip empty tool-only stub cards and populate `toolCall.displayName` / `answerRecord` on real OpenAPI tool calls and guidance cards.
- **Preserve real domain tools & HITL gates:** Keep `get_customer_context`, `get_wire_context`, `verify_member_identity`, `issue_replacement_card` (`NEEDS_CONFIRMATION`), and `create_follow_up_case` (`NEEDS_CONFIRMATION`).
- **SOP checklists live natively in `guidanceInstructions`:** Step-by-step agent checklists should be rendered as structured markdown inside native Companion `guidanceInstructions` cards rather than via a stateful shadow stepper.
