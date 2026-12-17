# Agent-only tool data

**Status:** approved · **Owner:** Bobby · **Roadmap:** [entry](../roadmap/voice-pilot-port-candidates.md)

---

## Definition of done

- **Kind of work:** gateway approval, tool callback, and event audience code in
  `middleware/gateway`; one Kit client change; the demo tools app schema if the
  approval reference needs declaring. No cockpit layout, no Companion guidance.
- **Green at delivery:** `make check`, `make ci`. Runtime stage: local — `make ci`
  builds; no deploy.
- **Proof types the rows may claim:** Code.
- **Not proven here:** what CES sends on live tool calls; that is an open
  question below, answered from source.
- **Game-time tools:** one live session with the caller seat open while the
  agent approves a card, to confirm no tool event reaches the caller screen and
  the tool route receives the approval reference.

---

## Summary

Approving a tool today can put agent-only data on the caller's screen, and a
tool can run without the approval that was supposed to gate it. This spec keeps
every tool event on the agent seat, binds each gated tool run to the one
approval that authorized it, strips values the model invents for fields only the
gateway may set, makes the session fallback visible, lets tool callbacks reach
their own authentication, and stops raw results and generic receipts from
reaching Google's card.

**Why now:** these are the only audit findings that leak data or let an action
run unapproved.

---

## Assumptions

1. **CES sends a placeholder session for model-initiated tool calls** — the
   built-in `$context.session_id` sends the literal `tool-execution-session-id`,
   and end-user metadata arrives as the literal `gka_end_user_metadata`. Rests on
   pilot captures of September 11, 2026; not re-verified against the console.
2. **Models fill reserved fields even when the schema marks them optional** —
   rests on a pilot capture (pilot `companion-kit/docs/upstream-notes.md:509-513`).
3. **CONFIRM parameters reach the tool call** — CONFIRM runs the tool (console
   `docs/reference/qa-log.md` UIM-45, live). That extra gateway-supplied parameters pass
   through unchanged rests on one pilot capture; open question 3.
4. **The console runs one gateway instance** — the memory store and process
   locks assume it (`docs/guides/deployment.md:25-27`).

---

## Scope

### Req matrix

Quoted from [scope](../deliverable/scope.md); scope wins if they differ.

| Req | Type | Shall | Acceptance | Verified |
|---|---|---|---|---|
| `01-gate-tool-events-agent-only` | Code | When the gateway records a gate tool execution in any state, the gateway shall make that event visible to the agent seat only | Caller stream and caller replay contain no gate tool execution events; a test covers running, failed, and completed records | `test_gate_tool_events_are_visible_to_agent_seat_only` |
| `02-gated-tool-runs-only-with-its-approval` | Code | When a gated tool callback arrives, the gateway shall run it only for an approved execution on that conversation whose executed values equal the approved values, and shall complete only that approval | A callback without an approval is refused; a call of the same action does not complete a different pending gate; changed values are refused | `test_order_new_card_requires_matching_approval_reference`, `test_order_new_card_rejects_mismatched_or_reused_approval_reference`, `test_order_new_card_rejects_argument_mismatch`, `test_find_duplicate_cases_does_not_complete_pending_gate` |
| `03-reserved-fields-never-reach-confirm` | Code | When a tool proposal carries a reserved key, matched without regard to case, the gateway shall remove it from the stored gate record and from the CONFIRM parameters | A model-supplied session header and confirmation reference are absent from the record and CONFIRM for every gated action | `test_reserved_keys_are_stripped_from_input_parameters_and_parameter_summary`, `test_confirm_gate_strips_case_insensitive_reserved_keys_and_injects_gateway_approval_reference` |
| `12-tool-session-fallback-logged` | Code | When a tool call's session header is a known placeholder, the gateway shall log the fallback by header class without the value | Both known placeholders produce a log entry without the value; the identity probe does not report success on a fallback | `test_identity_probe_fails_with_422_on_known_placeholder_sessions`, `test_resolve_call_logs_placeholder_session_without_value` |
| `13-tool-callbacks-reach-their-auth` | Code | When a tool callback carries an `Origin` header, the gateway shall apply the tool's own authentication instead of the browser-origin guard | A foreign `Origin` with a valid token is handled; with an invalid token it gets 401, not 403 | `test_foreign_origin_reaches_companion_tool_auth_not_browser_guard` |
| `14-raw-tool-results-not-previewed` | Code | The Kit client shall not copy a raw tool result into a tool record's preview | `respondToTool` leaves the preview empty or bounded, with a test | `client.test.ts:respondToTool leaves resultPreview empty or undefined` |
| `15-completion-receipts-known-outcomes` | Code | When a tool completes, the gateway shall attach a receipt only for a configured known outcome | An unrecognized result carries no receipt instead of "Tool completed." | `test_completed_tool_attaches_receipt_only_for_known_outcome`, `test_complete_gate_by_action_attaches_receipt_only_for_known_outcome` |

### Out of scope

- **Failing closed when the session is a placeholder** — deferred until open
  question 1 is answered; row `12` makes the fallback visible meanwhile.
- **A member lookup contract or verified member binding** — deferred with the
  same question.
- **Retrying approvals** — out by decision; see
  [tool approval lifecycle](tool-approval-lifecycle.md).

---

## Architecture and data flow

### Components

```text
Agent Assist ── push ──> provider_events normalizer ──> gate record + tool events
     ▲                                                        │
     │ CONFIRM (answer record, approved parameters, approval reference)
     │                                                        ▼
Kit gate route ──> kit/service.py ──> provider (Dialogflow)   event stream
                                                              (agent audience)
CES tool call ──> companion_tools routes ──> service ──> gate completion
```

- **Event audience:** gate tool events are stored with no audience today, which
  the stream treats as every seat (`gw/runtime/store.py:33-39`,
  `gw/events/stream.py:152-157`). Set the agent audience on the running
  placeholder (`gw/kit/repository.py:1041-1056`), the failure record
  (`:1126-1137`), and the completion record (`gw/kit/gate_completion.py:135-150`),
  matching every other Kit and provider append.
- **Approval binding:** completion is keyed by conversation and action
  (`gw/companion_tools/service.py:156-177,197-230`,
  `gw/kit/gate_completion.py:44-54`), and the preview tool runs with no approval
  check (`gw/companion_tools/routes.py:149-163`). The gateway mints a single-use
  approval reference per CONFIRM, sends it in the CONFIRM parameters, and gated
  tool routes require and consume it, comparing the executed values with the
  frozen approved values. The demo tools app schema declares the reference
  (`demo-build/demo-example/03-build/live-companion/configure/tools-app/`).
- **Reserved keys:** one case-insensitive list, applied where the gate record is
  built and where CONFIRM parameters are merged
  (`gw/provider_events/normalizer.py:732-759`, `gw/kit/service.py:637-650`).
- **Session fallback:** the tool repository maps a placeholder to the current
  call silently (`gw/companion_tools/repository.py:81-102`), and the identity
  probe reports success (`gw/companion_tools/service.py:97-101`). Log the header
  class on every fallback and report the fallback in the probe.
- **Origin guard:** the browser-origin middleware exempts only provider events
  (`gw/main.py:363-366`); exempt the companion tool paths so their OIDC check
  decides.
- **Raw preview:** `respondToTool` copies the result into `resultPreview`
  (`middleware/client/src/core/client.ts:1153`).
- **Receipts:** provider completions read "Tool completed."
  (`gw/provider_events/normalizer.py:683-689`) and gate completions build a
  receipt from the raw preview (`gw/kit/gate_completion.py:105-109`). Receipts
  come from configured known outcomes, following the configuration pattern for
  review fields (`gw/config.py:36-47`).

`gw/` is `middleware/gateway/src/companion_gateway/`.

### Errors

| Condition | Status | Body |
|---|---|---|
| Gated tool called without a valid approval reference | 403 | Stable code naming the missing approval; no arguments echoed |
| Approval reference already consumed | 409 | Stable code; the original completion stands |
| Executed values differ from approved values | 409 | Stable code naming which field changed, never its value |

---

## Invariants

1. **Agent audience for tool data** — no tool argument, result, receipt, or
   answer record is stored without the agent audience.
2. **No run on the model's word** — a gated tool never runs unless the gateway
   issued the approval it presents.
3. **Reserved values come from the gateway** — the session header and approval
   reference in CONFIRM are always the gateway's, never the model's.
4. **No values in logs** — logs name header classes and field names, never
   values.

---

## Verification

| Req | Design mapping | Method |
|---|---|---|
| `01-gate-tool-events-agent-only` | Audience on the three gate records | Gateway test: caller `StreamGrant` sees none of running, failed, completed |
| `02-gated-tool-runs-only-with-its-approval` | Approval reference, value comparison, completion by approval | Gateway tests: missing reference, reused reference, changed value, second pending gate untouched |
| `03-reserved-fields-never-reach-confirm` | Reserved-key list | Normalizer and Kit service tests with mixed-case reserved keys |
| `12-tool-session-fallback-logged` | Fallback logging and probe | Companion tools test with both placeholders; log capture has no value |
| `13-tool-callbacks-reach-their-auth` | Origin exemption for tool paths | App test: foreign `Origin` with valid and invalid tokens |
| `14-raw-tool-results-not-previewed` | `respondToTool` | Kit client test |
| `15-completion-receipts-known-outcomes` | Known-outcome configuration | Normalizer and gate completion tests |

Run before candidate review:

```bash
make check
make ci
```

### Deviations

| Assumption or design point | What turned out true | What was done | Disposition |
|---|---|---|---|

---

## Open questions

| Question | Affects | Owner | Blocks | Finding |
|---|---|---|---|---|
| What session context can CES pass to an OpenAPI tool call, for model-initiated calls and for calls made after CONFIRM: built-in `$context.session_id`, `x-ces-session-context`, custom variables, end-user metadata? | Deferred fail-closed binding and member lookup | Source review | Nothing in this spec | |
| Does CES send an `Origin` header on tool calls? | `13` | Source review | Nothing | |
| Does CES pass gateway-supplied CONFIRM parameters, such as an approval reference the model never proposed, to the tool call unchanged? | `02` design | Source review | `02` | |
| Does the injected session header appear in a pending proposal's `inputParameters`, which CONFIRM would echo back? | `03` | Source review | Nothing | |
