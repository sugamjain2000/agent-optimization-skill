# Call end and summary

**Status:** draft · **Scope:** approved · **Owner:** Bobby · **Roadmap:** [entry](../roadmap/voice-pilot-port-candidates.md)

---

## Definition of done

Call lifecycle and cleanup, Kit summary operations, and post-call controls in both assistance renderers. Every quoted acceptance condition has its named evidence.
Run `make check` and `make ci` on the implementation candidate. This spec
authorizes no deployment. Browser, listening, and live-provider checks are
on-demand evidence, not new repository gates; they cannot be claimed from
unit tests. Keep unmet acceptance conditions unverified.

**Proof types:** Code. Runtime stage: local candidate build; no cloud release.
Any listening or live-provider acceptance remains separate evidence.

---

## Summary

End settles work already submitted to the provider, releases call resources within explicit bounds, and leaves the agent able to generate and rate a summary. A timed-out summary can be requested again without leaving an endless spinner or allowing an old response to replace a newer summary.

---

## Assumptions

1. Existing gateway authority permits summary and feedback after End; the frontend currently ties these callbacks to stream readiness. See `frontend/src/hosts/console/useLiveConsole.ts` and `middleware/gateway/tests/test_presenter_kit_authority.py`.
2. `calls/service.py::_drain_cleanup` may attempt orphan cleanup before pending setup settles. `calls/repository.py::claim_cleanup` retries without an attempt cap. Both are application defects identified in the backend audit.
3. Google's handling of late final transcripts and summary requests after completion is not established by local tests. Preserve the current late-transcript policy until the source question below is answered.

---

## Scope

### Req matrix

Quoted from [scope](../deliverable/scope.md); scope wins if they differ.

| Req | Type | Shall | Acceptance | Verified |
|---|---|---|---|---|
| `22-end-settles-in-flight-provider-work` | Code | When the presenter ends a call while a turn submission or provider setup is in flight, the gateway shall settle that work within a bound before completing the Agent Assist conversation | Ending during a delayed setup leaves no live conversation; ending during a send does not complete Google under the turn | `middleware/gateway/tests/test_call_terminal_lifecycle.py:test_end_waits_for_in_flight_submission_and_settles,test_delayed_provider_setup_completes_conversation_after_end_or_reset` |
| `23-summary-retry-after-unknown` | Code | If a summary's provider outcome stays unknown past its deadline, then the gateway shall mark it failed and accept a new summary request | After a simulated timeout the summary fails and a second request is accepted | `middleware/gateway/tests/test_kit_summary_feedback.py:test_summary_timeout_expires_to_failed_and_retry_retains_timeout,test_late_summary_result_cannot_complete_replacement_request,test_summary_deadline_reconciliation_expires_waiting_operation` |
| `32-summary-available-after-end` | Code | When a live call ends, the console shall keep summary generation and feedback available until wrap-up | After End the agent can request a summary and rate it in both renderers | `middleware/gateway/tests/test_presenter_event_routes.py:test_presenter_post_call_event_replay_allowed_while_stream_inactive; frontend/src/hosts/console/useLiveConsole.test.tsx; frontend/src/hosts/console/ConsoleApp.test.tsx; middleware/client/tests/uim-host.test.ts` |
| `51-cleanup-retries-capped` | Code | If cleanup of a call's provider, media, or access resources keeps failing, then the gateway shall stop after a bounded number of attempts and mark that cleanup exhausted | Repeated injected cleanup failures end in an exhausted state that readiness and the call record show | `middleware/gateway/tests/test_call_terminal_lifecycle.py:test_cleanup_retries_capped_and_exhausted_fences_capacity,test_cleanup_concurrent_claims_are_fenced` |
| `53-summary-view-on-end` | Code | When a live call ends, the assist panel shall switch to its summary view once | After End the summary view is selected; a later manual switch by the agent is kept | `frontend/src/cockpit/assist/AssistPanelView.test.tsx; middleware/client/tests/uim-host.test.ts` |

### Out of scope

The four `later` rows and deferred product/platform changes in scope remain
excluded. The voice pilot stays read-only.

---

## Architecture and data flow

**End ordering.** In `middleware/gateway/src/companion_gateway/calls/`,
register terminal intent first so new turns cannot enter. Coordinate provider
setup and submission with the conversation fence from
[presenter turn delivery](presenter-turn-delivery.md). Wait only within the
configured provider operation bounds; an expired wait records uncertainty,
rather than treating cleanup as complete. A setup that finishes late must
complete its newly created conversation even after End or reset. Do not hold a
synchronous repository lock while awaiting provider work.

**Cleanup.** Extend `CleanupProgressRecord`, `CleanupState`, and
`CallLifecycleSettings` in `calls/models.py` with a persisted attempt count,
an `exhausted` state, and a positive attempt limit. Claiming an attempt and
incrementing its count is transactional. Use five attempts as the initial
implementation default, retaining the existing retry interval. Reconciliation
must stop claiming exhausted targets; readiness reports incomplete cleanup
without claiming the provider was closed. Keep provider, media, and access
outcomes separate. Exhaustion must not silently reopen admission.

**Summary retry.** In `kit/service.py` and `kit/repository.py`, expire an
unknown summary operation against its own persisted deadline. Start with a
120-second application deadline, independent of the widget spinner. A fresh
request identity is accepted after failure; retries of the old identity retain
its old result. Correlate late results to their original operation so they
cannot finish a replacement request. Expiry must run through reconciliation or
request-time repair as well as any local timer.

**Post-call host.** Split live interaction readiness from post-call summary and
feedback authority in `useLiveConsole.ts`, `ConsoleApp.tsx`,
`LiveAssistPanel.tsx`, and the Kit's `useUimHost.ts`. Keep the conversation
binding and accepted summary state until reset/wrap-up. Provide an authorized
result path after the live stream closes. The current presenter GET event
replay route shares the stream's active-call-only guard. Split those policies:
allow authenticated, controller-owned post-call reads on
`GET /api/demo/presenter/calls/{call_id}/events`, while leaving SSE and live
mutations active-only. Read back summary/operation events after submission and
while its outcome is pending, stopping on completion, failure, deadline, reset,
or loss of authority. Keep the agent audience and exact call ownership checks.
Give the native host per-capability enablement so summary and feedback work
without enabling questions, suggested-reply sends, or tool approval.

**Summary selection.** Switch each renderer to Summary once on the transition
to ended for that call. Preserve subsequent manual tab changes and clear the
transition marker on a new call. Keep summary content in the right panel.

---

## Invariants

1. End stops new work before it settles old work.
2. A late setup or summary result cannot change a replacement call.
3. Cleanup exhaustion is a visible unresolved outcome, never successful cleanup.
4. Post-call summary authority does not authorize live tool execution.

---

## Verification

| Req | Design mapping | Method |
|---|---|---|
| `22-end-settles-in-flight-provider-work` | Call terminal intent and provider fence | Extend gateway call lifecycle tests with delayed setup and turn submission; assert completion ordering and late-setup cleanup. |
| `23-summary-retry-after-unknown` | Persisted summary deadline and request identity | Extend `test_kit_summary_feedback.py` with timeout, fresh retry, and late-old-result cases using a controlled clock. |
| `32-summary-available-after-end` | Independent post-call callbacks and result delivery | Gateway authority tests plus `useLiveConsole` and UIM host tests: End, request summary, deliver result, rate it, reject live approval. |
| `51-cleanup-retries-capped` | Transactional cleanup count and exhaustion | Call repository/reconciliation tests for five failed attempts, concurrent claims, restart, and readiness showing exhaustion. |
| `53-summary-view-on-end` | Per-call End transition | React and UIM host tests: select Summary on End once, manually leave it, process another update without switching back. |

### Deviations

| Assumption or design point | What turned out true | What was done | Disposition |
|---|---|---|---|

---

## Open questions

| Question | Affects | Owner | Blocks | Finding |
|---|---|---|---|---|
| How late can final voice transcripts arrive after End, and can they be drained before completing Google without exceeding the end bound? | Deferred late-transcript policy | Source review | No selected row; preserve the current policy | |
