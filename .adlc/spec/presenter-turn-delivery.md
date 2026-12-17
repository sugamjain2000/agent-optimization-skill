# Presenter turn delivery

**Status:** approved · **Owner:** Bobby · **Roadmap:** [entry](../roadmap/voice-pilot-port-candidates.md)

---

## Definition of done

- **Kind of work:** presenter and paired message dispatch in `middleware/gateway`;
  the live console host, composer, presenter session, and voice call hooks in
  `frontend/src/`; the Kit client's feedback request.
- **Green at delivery:** `make check`, `make ci`. Runtime stage: local — `make ci`
  builds; no deploy.
- **Proof types the rows may claim:** Code.
- **Not proven here:** how often these failures happen in live use; the defects
  are shown in code and gateway tests, not logs.
- **Game-time tools:** one live session rating a suggestion and sending turns,
  to confirm ratings succeed and nothing is shown as delivered that was not.

---

## Summary

The presenter cannot trust what the console says about their own turns. A turn
Agent Assist rejected is shown as delivered, a typed draft vanishes when
delivery fails, one failed lease renewal tears down the cockpit and its audio,
an unanswered microphone prompt freezes Start, and every suggestion rating is
rejected by the gateway. The gateway also lets a question overtake a turn and
accepts typed turns on a voice call. This spec makes delivery state honest from
gateway to composer and removes each of those failure paths.

**Why now:** ratings failing on every click and turns silently lost are visible
in any ordinary live demo.

---

## Assumptions

1. **The gateway saves and publishes a turn before calling Agent Assist** —
   `gw/presenter/messages.py:716-760`; a known provider failure raises with
   status 502 and an unknown outcome with 503
   `PROVIDER_MESSAGE_OUTCOME_UNKNOWN`.
2. **Retrying a turn with the same message ID is safe** — the gateway's own
   tests redeliver an unknown outcome and repeat a known failure
   (`middleware/gateway/tests/test_presenter_messages.py:570-626`).
3. **The canonical Kit state never advances the committed turn index** — it
   starts at -1 (`middleware/client/src/core/canonical-reducer.ts:32`) and only
   the legacy reducer advances it (`middleware/client/src/core/reducer.ts:185-197`).
4. **One gateway instance** — process locks suffice for ordering
   (`docs/guides/deployment.md:25-27`).

---

## Scope

### Req matrix

| Req | Type | Shall | Acceptance | Verified |
|---|---|---|---|---|
| `24-one-provider-submission-per-conversation` | Code | The gateway shall send at most one turn or question per conversation to Agent Assist at a time, in transcript order | A message and an inquiry sent together reach the provider in order | `middleware/gateway/tests/test_presenter_runtime_composition.py:test_inquiry_waits_for_inflight_turn_submission_lock,test_turn_waits_for_inflight_inquiry_submission_lock` |
| `25-voice-calls-refuse-typed-turns` | Code | When a typed turn is posted to a voice call, the gateway shall refuse it | Presenter and paired message routes return a conflict for a voice call | `middleware/gateway/tests/test_presenter_messages.py:test_presenter_post_message_rejects_typed_turn_on_voice_call; middleware/gateway/tests/test_paired_messages.py:test_paired_post_message_rejects_typed_turn_on_voice_call` |
| `29-agent-turn-delivery-is-honest` | Code | If the gateway answers a turn with a server error after saving it, then the console host shall show the turn as not delivered, retry an unknown outcome with the same message ID, and show a known failure on that message | A test with a 502 after save shows the failure; a 503 unknown outcome retries with the same ID | `frontend/src/hosts/console/useLiveConsole.test.tsx`, `middleware/gateway/tests/test_presenter_messages.py:test_presenter_post_message_publishes_delivery_failure_event_on_provider_error` |
| `30-composer-keeps-text-until-delivered` | Code | While a turn is being delivered, the composer shall show that it is sending, keep focus, and keep the text until delivery succeeds without overwriting a newer staged reply | A refused or failed delivery leaves the text; a reply staged during a send survives | `frontend/src/cockpit/transcript/TurnComposers.test.tsx` |
| `31-lease-survives-transient-renewal-failure` | Code | If a controller lease renewal fails with a network error or server error, then the console shall retry until the lease expires and shall end control only on conflict or expiry | A 503 renewal keeps the cockpit, audio, and queue; a 409 ends control | `frontend/src/hosts/console/usePresenterSession.test.tsx` |
| `33-microphone-prompt-deadline` | Code | If the browser microphone prompt is not answered within a deadline, then the console shall stop waiting, restore Start, and release a late grant | A stalled prompt restores Start; a grant after the deadline is released | `frontend/src/media/usePresenterVoiceCall.test.tsx` |
| `40-live-feedback-accepted` | Code | When the agent rates a suggestion in the live console, the Kit client shall send feedback the gateway accepts | A Kit test on the `companion_event_v1` path sends a valid turn index or none; a gateway test accepts it; a live rating returns success | `middleware/client/tests/client.test.ts`, `middleware/gateway/tests/test_contract.py:test_companion_event_contract_accepts_feedback_without_turn_index` |

### Out of scope

- **Pilot per-message delivery UI** — the pilot's chat test page state is the
  pattern, not code to copy; its composer sets state inside an effect and
  overwrites newer drafts.

---

## Architecture and data flow

### Components

```text
composer ──> useLiveConsole queue ──> presenter API ──> gateway messages
   ▲  sending / not delivered            │                 │ save + publish
   │                                     │                 │ per-conversation submission lock
   └──── delivery state per message ◀────┘                 ▼
                                                    Agent Assist analyzeContent
```

- **Ordering:** message dispatch holds one process-wide lock
  (`gw/presenter/messages.py:695-704`, `gw/calls/messages.py:555-566`) and Kit
  inquiries hold a separate one (`gw/kit/service.py:174,199`), so sends in
  different calls wait on each other while a question can overtake a turn.
  Replace both with one submission lock per conversation shared by turns and
  inquiries.
- **Modality:** live-call checks never look at modality
  (`gw/presenter/messages.py:521-534`, `gw/calls/messages.py:490-503`); refuse
  typed turns when the call is voice.
- **Delivery honesty:** the host treats any 5xx as "maybe", replays, finds its
  own saved turn, and returns delivered with no notice
  (`frontend/src/hosts/console/useLiveConsole.ts:99-102,540-552`). A known
  failure (502) marks that message not delivered; an unknown outcome (503) is
  retried with the same message ID, bounded, before it is marked not delivered.
  So a reload shows the same state, the gateway publishes a delivery failure
  event for the turn when it records a known failure
  (`gw/presenter/messages.py:811-831` records it without an event today).
- **Composer:** the composer clears as soon as the message is queued
  (`frontend/src/cockpit/transcript/TurnComposers.tsx:73`). It shows sending
  state, keeps focus, clears only on delivery, and keeps a reply staged during
  the send.
- **Lease renewal:** any renewal error clears authority, which unmounts the
  cockpit, closes audio, and resets the queue
  (`frontend/src/hosts/console/usePresenterSession.ts:155-172`). Retry network
  and 5xx failures on the renewal interval until the lease would expire; end
  control on 409 or expiry only.
- **Microphone deadline:** the console waits indefinitely for `getUserMedia`
  while Start stays frozen (`frontend/src/media/usePresenterVoiceCall.ts:224-235`,
  `frontend/src/media/VoiceMediaResources.ts:149`). Add a 20-second deadline,
  matching the pilot's bounded wait (pilot
  `frontend/src/features/telephony/useTwilioDevice.ts:14-21`), and stop any
  track granted after it.
- **Feedback:** the Kit sends `turnIndex: lastCommittedTurnIndex`, -1 on the live
  path (`middleware/client/src/core/client.ts:1291`), and the gateway requires
  0 or more (`gw/kit/models.py:122`). Omit the index when it is below zero;
  the gateway field is optional.

`gw/` is `middleware/gateway/src/companion_gateway/`.

### Errors

| Condition | Status | Body |
|---|---|---|
| Typed turn on a voice call | 409 | Stable code naming the modality |
| Known provider failure for a turn | 502 | Existing code; a delivery failure event is published |

---

## Invariants

1. **Delivered means acknowledged** — the console never marks a turn delivered
   on the strength of its own saved copy.
2. **Typed text is never lost silently** — a draft leaves the composer only when
   its turn is delivered or the presenter clears it.
3. **One transient error never ends control** — authority ends only on conflict
   or expiry.

---

## Verification

| Req | Design mapping | Method |
|---|---|---|
| `24-one-provider-submission-per-conversation` | Per-conversation submission lock | Gateway test interleaving a message and an inquiry |
| `25-voice-calls-refuse-typed-turns` | Modality check | Presenter and paired message route tests |
| `29-agent-turn-delivery-is-honest` | Host delivery state; failure event | `useLiveConsole` tests for 502 and 503; gateway messages test for the event |
| `30-composer-keeps-text-until-delivered` | Composer sending state | `TurnComposers` tests for failure and staged reply |
| `31-lease-survives-transient-renewal-failure` | Renewal retry | `usePresenterSession` tests for 503 and 409 |
| `33-microphone-prompt-deadline` | Deadline and late grant release | `usePresenterVoiceCall` test with a stalled prompt |
| `40-live-feedback-accepted` | Omit negative turn index | Kit client test on the canonical path; gateway feedback test without an index |

Run before candidate review:

```bash
make check
make ci
```

### Deviations

| Assumption or design point | What turned out true | What was done | Disposition |
|---|---|---|---|
