# Tool approval lifecycle

**Status:** approved · **Owner:** Bobby · **Roadmap:** [entry](../roadmap/voice-pilot-port-candidates.md)

---

## Definition of done

- **Kind of work:** gateway gate capture, dispatch, and release in
  `middleware/gateway`; Kit client gate failure handling; host notices; the
  React gate card's Reject. No change to what Google's card displays; that is
  [native tool card and questions](native-tool-card-and-questions.md).
- **Green at delivery:** `make check`, `make ci`. Runtime stage: local — `make ci`
  builds; no deploy.
- **Proof types the rows may claim:** Code; Platform for `58`.
- **Not proven here:** whether Google's native card can decline; that is an open
  question with a bug draft if it cannot.
- **Game-time tools:** one live session to decline a proposal through CANCEL and
  record what Agent Assist does next (row `58`), unless source review settles
  it.

---

## Summary

Approvals fail in ways a presenter cannot recover from: the console offers
approvals that can never succeed, a redelivered message reopens a finished
proposal, a failed approval blocks that action for the rest of the call, and
after a failure the card invites a retry the gateway always refuses. There is
also no way to decline, although the Dialogflow API defines a CANCEL action for
exactly that. This spec offers only approvals that can run, keeps gate state
moving forward, releases a failed action for Companion's next proposal, shows a
failed approval's reason without a retry, and wires decline to CANCEL.

**Why now:** a demo approval that fails once currently leaves the presenter
stuck for the rest of the call.

**Decided on September 14, 2026:** no retry after a failed approval. A
misconfiguration fails again in front of the customer, and an unknown outcome
may already have run the tool, so a retry risks a duplicate write. Recovery is
Companion's next proposal of the action, which row `07` unblocks.

---

## Assumptions

1. **CONFIRM runs the tool and answers with an empty body** — the outcome
   arrives on Pub/Sub. Rests on console `docs/reference/qa-log.md` UIM-45, live.
2. **CANCEL declines a pending proposal** — `SuggestionInput.Action.CANCEL` is
   documented as "the user chooses to not make the tool call", only for calls
   waiting for confirmation, in `google-cloud-dialogflow` 2.51.0. Not exercised;
   row `58` records the behavior.
3. **The proactive path publishes no completion after CONFIRM** — console
   `docs/reference/qa-log.md` UIM-72, live; the gateway completes the gate from its tool
   route.
4. **The console's CONFIRM limits are its own** — ten parameters and 200
   characters per value (`gw/provider/dialogflow.py:52-53,430-431`); Agent
   Assist's real limits are an open question.
5. **Pub/Sub can redeliver older messages** — at-least-once delivery; whether
   Agent Assist itself resends a pending proposal after CONFIRM is an open
   question.

---

## Scope

### Req matrix

| Req | Type | Shall | Acceptance | Verified |
|---|---|---|---|---|
| `04-approval-parameters-fail-closed` | Code | If a proposal's parameters cannot be replayed exactly within one shared count and length limit, then the gateway shall not offer the approval and shall state why | Eleven parameters, a value over the length limit, and a blank edit each produce a non-actionable card with a reason; normalizer and Dialogflow client use one limit | `tests/test_kit_contract.py:test_gate_rejects_blank_string_overrides`, `tests/test_provider_transport.py:test_dialogflow_submit_suggestion_input_guards_parameter_bounds`, `tests/test_provider_events_normalizer.py:test_normalizer_converts_over_limit_parameters_to_failed_proposal` |
| `05-confirm-only-for-runnable-actions` | Code | The gateway shall offer an approval only for a configured action it can run whose answer record belongs to the conversation | An unknown action and an answer record from another project produce no pending gate | `tests/test_provider_events_normalizer.py:test_normalizer_filters_unrunnable_action_and_foreign_answer_record` |
| `06-gate-state-never-goes-backwards` | Code | When a redelivered or older provider message reports a gate state, the gateway shall keep the newer terminal or application-observed state | Replaying a proposal after completion emits no pending gate and leaves the stored state unchanged | `tests/test_provider_events_repository.py:test_register_tool_gate_answer_records_preserves_monotonic_state`, `middleware/client/tests/reducer.test.ts` |
| `07-terminal-provider-state-releases-action` | Code | When Agent Assist reports a gate tool as failed or cancelled, the gateway shall release that action for a new proposal | The next proposal of the same action is offered instead of refused with `GATE_ACTION_PENDING` | `tests/test_kit_gate_completion.py:test_release_gate_by_action_clears_the_index`, `tests/test_kit_gate_completion.py:test_terminal_provider_state_releases_action_for_next_proposal` |
| `08-gate-failures-recorded` | Code | If an error occurs after a gate is recorded and before CONFIRM is sent, then the gateway shall record a failure for that gate | An injected binding lookup error leaves a failed record, and a retry does not answer "submitted" | `tests/test_kit_contract.py:test_gate_confirm_late_failure_is_recorded_and_cannot_retry` |
| `11-failed-approval-shows-reason-without-retry` | Code | If an approval fails, the Kit and the console host shall remove the run control for that execution and show the reason in plain words, and while the outcome is unknown they shall show that the result is pending | A definite failure shows its reason and no run or retry control; an unknown outcome shows a pending state until a result arrives; a failed POST does not reopen a gate the stream already confirmed; a later proposal of the same action can be approved | `middleware/client/tests/client-races.test.ts`, `middleware/client/tests/uim-host.test.ts` |
| `46-agent-can-decline-a-proposal` | Code | When the agent declines a pending tool proposal, the gateway shall send a CANCEL suggestion input for that proposal's answer record and record the proposal as declined | The React card's Reject reaches the gateway; the provider request carries action `CANCEL` and the answer record; the card leaves the pending state; `GATE_REJECT_UNSUPPORTED` is gone | `tests/test_provider_transport.py:test_dialogflow_submit_suggestion_input_allows_cancel_with_empty_parameters`, `tests/test_kit_contract.py:test_gate_reject_declines_proposal_via_cancel`, `tests/test_presenter_kit_authority.py:test_presenter_authority_drives_all_kit_operation_gates_and_post_call_policy` |
| `58-agent-assist-honors-cancel` | Platform | When the gateway sends CANCEL for a proposal waiting for confirmation, Agent Assist shall not run the tool and shall stop presenting that proposal as pending | A dated record in `docs/` states what Agent Assist does after CANCEL, from source or a live capture | `docs/reference/qa-log.md:UIM-88` |

### Out of scope

- **Retrying a failed approval** — out by decision.
- **REVISE for read-only tools** — the API reserves REVISE for tools that only
  read; Google's card always sends CONFIRM, and nothing here depends on it.
- **A decline control inside Google's native card** — Google owns that surface;
  open question 2 decides between a console control and a bug.

---

## Architecture and data flow

### Components

```text
push ──> normalizer: gate candidate ──> duplicate check ──> gate record ──> gate.pending
                                          (moved before)     (monotonic)    (runnable only)
agent ──> Kit confirmGate(approved) ──> kit/service.py gate ──> Dialogflow suggestionInput
                                                                  CONFIRM or CANCEL
provider FAILED/CANCELLED ──> release action index ──> next proposal offered
```

- **Shared limits:** the normalizer keeps up to 32 CONFIRM parameters and drops
  values over 200 characters while still offering the gate
  (`gw/provider_events/normalizer.py:727-759`); the client refuses more than ten
  (`gw/provider/dialogflow.py:52-53,430-431`). One set of constants; a proposal
  outside them becomes a non-actionable card with a reason. Blank edits fail
  validation in this change; the current validator checks key syntax and length
  but does not reject blank strings (`gw/kit/models.py:136-153`).
  Count gateway-injected metadata in the final CONFIRM payload too; reserve its
  capacity before offering the proposal so row `02` cannot make an otherwise
  valid approval exceed the shared limit.
- **Runnable only:** gate capture emits `gate.pending` for any
  `NEEDS_CONFIRMATION` (`gw/provider_events/normalizer.py:1174-1194`,
  `gw/provider_events/repository.py:445-512`). Offer only actions configured and
  composed in this deployment whose answer record sits under this
  conversation's project and location.
- **Monotonic state:** gate records are written before the duplicate-delivery
  check and each write overwrites state
  (`gw/provider_events/application.py:356-365`,
  `gw/provider_events/repository.py:481-500,774`). Move the write after the
  check; terminal and application-observed states never return to pending. The
  Kit reducer re-adds any `gate_pending`
  (`middleware/client/src/core/canonical-reducer.ts:354-357`); it must respect a
  terminal execution.
- **Release on terminal provider state:** the pending-gate index is released
  only by the tool route or a definite CONFIRM failure
  (`gw/kit/gate_completion.py:152`, `gw/kit/repository.py:1034-1039,1140`).
  Release it when Agent Assist reports FAILED or CANCELLED.
- **Record late failures:** errors after `begin_gate` that are not provider
  errors escape the handler (`gw/kit/service.py:638-669`,
  `gw/kit/provider.py:96-107`); record them as failures.
- **Failed approval display:** the Kit restores a failed gate to pending
  (`middleware/client/src/core/client.ts:1106-1131`) while the gateway replays
  the recorded failure for that execution (`gw/kit/service.py:627-631`). The Kit
  keeps stream truth, leaves a definite failure terminal with the gateway's
  reason, and shows an unknown outcome as pending. The host notice uses the
  gateway message instead of the HTTP status
  (`frontend/src/hosts/console/useLiveConsole.ts:706-711`,
  `middleware/client/src/core/client.ts:377-384`), and the Google host banner
  follows it (`middleware/client/src/uim/host.ts:231`).
- **Decline:** the gateway allows only CONFIRM
  (`gw/provider/dialogflow.py:49-52,426-427`) and answers REJECT with 501
  (`gw/kit/service.py:554-564`). Allow CANCEL, map the Kit's REJECT to CANCEL
  with the gate's answer record and no parameters, and record the gate as
  declined. The React card's Reject already sends REJECT
  (`frontend/src/cockpit/assist/proactive/GateCard.tsx:14-56`,
  `middleware/client/src/core/client.ts:1100`).

`gw/` is `middleware/gateway/src/companion_gateway/`.

### Errors

| Condition | Status | Body |
|---|---|---|
| Decline of a gate that is no longer pending | 409 | Stable code; current gate state |
| CANCEL rejected by Agent Assist | 502 | `GATE_PROVIDER_ERROR` with a plain reason; gate stays pending |
| Proposal outside the shared limits | none | No pending gate; the card carries a non-actionable reason |

---

## Invariants

1. **One CONFIRM per execution** — the gateway never sends CONFIRM twice for the
   same execution.
2. **Forward-only gate state** — a terminal gate never becomes pending again.
3. **No hidden business-value changes** — approved business values are never
   silently dropped or changed. Gateway-owned session and approval references
   remain internal metadata, not editable business arguments.

---

## Verification

| Req | Design mapping | Method |
|---|---|---|
| `04-approval-parameters-fail-closed` | Shared limits, non-actionable reason, blank edit validation | Normalizer, Kit model, and Dialogflow client tests |
| `05-confirm-only-for-runnable-actions` | Runnable-action filter | Provider events application test with unknown action and foreign answer record |
| `06-gate-state-never-goes-backwards` | Write after duplicate check; monotonic state; reducer rule | Application, repository, and Kit reducer tests replaying after completion |
| `07-terminal-provider-state-releases-action` | Release on FAILED and CANCELLED | Gate completion and repository tests |
| `08-gate-failures-recorded` | Failure recording in the gate handler | Kit service test with an injected binding lookup error |
| `11-failed-approval-shows-reason-without-retry` | Kit failure handling, host notice, Google host banner | Kit client races tests, `useLiveConsole` test, UIM host test |
| `46-agent-can-decline-a-proposal` | CANCEL action and REJECT mapping | Dialogflow transport test on the request body; Kit contract test |
| `58-agent-assist-honors-cancel` | Recorded platform behavior | Dated entry in `docs/reference/qa-log.md` from source review or a live capture |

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
| After CANCEL, does Agent Assist publish a cancelled tool call record, stop re-attaching the proposal to later cards, and tell Companion? | `46`, `58` | Source review | `58` | Settled in `docs/reference/qa-log.md` UIM-88: Agent Assist cancels tool execution via Action.CANCEL without executing the tool. |
| Does Google's UI Modules source have any decline path for Companion tool cards, or plans for one? If not, write a bug draft here for Bobby to file with the UI Modules team: the card offers Run and Rerun but no decline, while the API defines CANCEL. | Decline in the Google renderer | Source review | Nothing | |
| With decline wired, should the Google renderer get a console Decline control beside a pending proposal until Google ships one? | Decline in the Google renderer | Bobby, after the previous finding | Nothing | |
| What limits does Agent Assist apply to CONFIRM parameters (count, value length), and what does CES do when CONFIRM omits a proposed parameter? | `04` limit values | Source review | Nothing; the console limits apply until then | |
| Does Agent Assist resend `NEEDS_CONFIRMATION` for a proposal after CONFIRM, or report FAILED after the tool route succeeded? | `06` severity | Source review | Nothing | |
