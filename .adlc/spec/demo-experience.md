# Demo experience

## Summary

Seven changes to what a prospect sees during a two-browser Agent Assist demo,
settled with Bobby on 2026-09-06 and recorded as rows in
`docs/requirements/`. The relay stops ending demo calls as failures and lets
the agent extend them; provider trouble stays on the agent's side of the
glass; Google's billing sample prompts are replaced by the demo pack's;
tool updates land on the card they belong to; the call ends on the summary
instead of dropping both seats to the lobby; Google's unpinned module is
watched for drift with the probes that found this month's surprises; and
voice enters scope through a comparison with the pilot's audio path.

Each unit names the files it changes under `middleware/relay`,
`middleware/client`, and `frontend`, and the command or live run that proves
it. Units are independent unless a dependency is stated.

## Scope

### In

- **U1 Call cap warns and extends.** Countdown notice on both seats for the
  last five minutes; agent can extend twice by fifteen minutes; reaching the
  cap ends the call as a completion.
- **U2 Provider outage stays agent-side.** The caller's turn always commits
  and reads as delivered; the agent seat shows a catching-up banner while
  guidance is late and a retry only on a real provider failure.
- **U3 Demo prompts in the module.** Google's three example prompts are
  hidden; three prompts owned by the host render in their place and ask
  through the console's reactive path.
- **U4 Tool updates ride the latest real card.** No synthetic "Tools" card
  on the live path.
- **U5 Voice comparison and rows.** A written comparison of this repo's media
  path against the pilot's, and a voice group in all three registers. The
  build itself is a separate entry.
- **U6 Module drift check.** `make module-drift` with a headless probe suite,
  a schedule, and a boot-time badge on the agent seat.
- **U7 End on the summary.** After End, the agent stays in the cockpit on the
  Summary tab; once a summary is saved, a prompt offers the lobby. The caller
  sees one closing line and returns to the brief.

### Out

- Building voice. U5 ends with rows and a comparison; `voice-turn-up` is its
  own roadmap entry because the pilot may hold a fuller audio path than the
  one vendored here.
- Pinning or vendoring Google's module bundle. Rejected in the interview;
  Google's updates are the point of U6.
- The presenter host (`/demo.html`) and guided demo (`/guided.html`). Out of
  the registers' scope and untouched here.
- Any new `companion_event_v1` kind. Every wire change below is an optional
  field on an existing payload.

## Architecture and data flow

### Components

```text
frontend/src/hosts/paired/*            seats: banner, Extend, wrap-up, caller closing line
frontend/src/cockpit/assist/uim/*      module host: prompt tiles, drift badge, bridge carrier rule
frontend/src/cockpit/assist/proactive  agent-only status banner
middleware/client/src/core/*           reducer: statuses, summary, deadline fields
middleware/client/src/uim/*            adapter: no change beyond U4's carrier
middleware/relay/src/aa_companion_relay/calls/*        deadline, extend, completion reason
middleware/relay/src/aa_companion_relay/calls/messages.py  delivery retry, agent-only status
scripts/module-drift.py + frontend/src/live-acceptance/module-probes.spec.ts   U6
docs/reference/google-ui-modules/module-pins.json            the QA'd bundle hashes
```

### U1 Call cap warns and extends

Today `CallLifecycleSettings.max_call_seconds` (default 1800,
`middleware/relay/src/aa_companion_relay/calls/models.py:87`, mirrored in
`config.py:83`) drives a deadline monitor: `CallLifecycleService.next_deadline_delay`
(`calls/service.py:611`) sleeps until `accepted_at + max_call_seconds`, and
`CallLifecycleRepository._deadline_reached` / `_request_duration_terminal`
(`calls/repository.py:1614-1645`) set `state="failed"`,
`failure_code="CALL_DURATION_EXCEEDED"`, and a `failure` terminal intent.
Both seats read the `conversation.state` event and drop to the lobby.

Change:

- Settings gain `deadline_warning_seconds` (default 300, 30 to 900),
  `extend_call_seconds` (default 900, 60 to 3600), `max_extensions`
  (default 2, 0 to 5); exposed under `[limits]` like `offer_lifetime_seconds`.
- `CallRecord` gains `extensions: int = 0` and `deadline_warned_at: datetime | None`.
  The deadline is `accepted_at + max_call_seconds + extensions * extend_call_seconds`,
  computed in one helper `call_deadline(call, settings)` used by the monitor,
  the repository, and the response mapper.
- The monitor wakes at the warning threshold as well as the deadline. At the
  threshold it appends one `conversation.state` event with the new optional
  fields `deadline_at` and `extensions_left`, visible to both audiences, and
  stamps `deadline_warned_at` so a restart does not warn twice.
- `POST /api/v1/calls/{id}` accepts action `extend` (beside `end` and
  `reset`), agent authority only, idempotent by key like the others. It
  increments `extensions`, clears `deadline_warned_at`, and appends a
  `conversation.state` event carrying the new deadline. `409 EXTENSIONS_EXHAUSTED`
  when `extensions == max_extensions`.
- Reaching the deadline calls the existing completion path (the one explicit
  End uses) with terminal reason `deadline`; `state` becomes `complete`,
  `failure_code` stays `None`, and the response and the final
  `conversation.state` carry `end_reason: "deadline"`. `CALL_DURATION_EXCEEDED`
  survives only as that reason string in the log, never as a failure.
- Frontend: `CallResponse` and the session's call view gain `deadlineAt`,
  `extensionsLeft`, `endReason`. `useRoomEntry` exposes `extendCall()`
  through the same `runCallAction` path as `endCall`
  (`frontend/src/hosts/paired/useRoomEntry.ts:597,773`). `ControlsPanel`
  (`frontend/src/cockpit/controls/ControlsPanel.tsx`) shows "This call ends in
  N minutes" with **Extend 15 minutes** while `extensionsLeft > 0`; the caller
  seat shows the same countdown line without the button.

### U2 Provider outage stays agent-side

Today a caller turn is dispatched to the provider and, on a 502 or 503,
`PairedMessageDispatcher.mark_failed` (`calls/messages.py:328`) moves the
message to `state="failed"`; the caller seat renders **Retry message**
(`frontend/src/hosts/paired/PairedCallExperience.tsx:281`).

Change:

- The human turn is appended to the call's event log as `message.upsert`
  before the provider dispatch, exactly as it is now, and its browser-visible
  state never leaves `delivered`. The provider dispatch keeps its identity
  (`request_id`, idempotency) and retries on 502, 503, and `RequestError`
  three times with 1, 2, and 4 second backoff before giving up.
- On the first failed attempt the relay appends an agent-only
  `companion_status` (`stage="proactive"`, `state="unavailable"`,
  `code="PROVIDER_RETRYING"`); on exhaustion, `state="failed"`,
  `code="PROVIDER_DELIVERY_FAILED"`, with `message` naming the turn's
  `message_id` so the agent's retry targets it. The existing `mark_failed`
  record stays server-side for the agent's retry route, which re-dispatches
  the same turn.
- The kit reducer already collects `companion_status` into `statuses`
  (`middleware/client/src/core/reducer.ts:555`). `ProactiveFeed`
  (`frontend/src/cockpit/assist/proactive/ProactiveFeed.tsx:55`) renders
  `unavailable` as one slim banner, "Agent Assist is catching up", that
  clears when the next `proactive_guidance` or `companion_message` arrives,
  and `failed` as the banner plus **Retry** wired to the existing agent
  retry. The caller seat's **Retry message** control and failed bubble state
  are removed; the caller's transcript is the human conversation and never
  reports the assistant's health.
- View 2 gets the same banner from the host (`UimAssistPanel`), above the
  module, from the same `statuses`.

### U3 Demo prompts in the module

Today `UimAssistPanel` injects a stylesheet hiding `.suggestion-subtitle`
(`frontend/src/cockpit/assist/uim/UimAssistPanel.tsx:148`) and re-checks the
selector at 0.8 s and 4 s after ready. Google's initial screen is
`.initial-screen > .suggestions-list > .suggestion-card` inside the module's
light DOM (probed live 2026-09-05).

Change:

- The pack gains `examplePrompts: [string, string, string]` on `DemoPack`
  (`frontend/src/demo-mode/pack.ts`); the paired host reads them from the
  selected pack (`selectedPack.ts`) and falls back to three neutral prompts
  in `frontend/src/cockpit/assist/uim/examplePrompts.ts` when no pack is
  selected. The pack validator requires exactly three, each under 80
  characters.
- The suppression rule widens to the whole Google list
  (`${ELEMENT} .initial-screen .suggestions-list { display: none; }`), and
  the host renders its own three tiles in a slot it owns, positioned where
  the list was (a container the host places over the module's
  `.initial-screen`). A tile click calls the panel's `onAsk` with the prompt
  and pushes the question through `pushReactiveTurns`, so the module shows
  the question and answer the way it does for its own composer (REQ-G4).
- The liveness check keeps its two-step timing but now fails loud on the
  seat when `.initial-screen` is absent after 4 s: "Module prompt slot not
  found; Google changed the module." No fallback to Google's copy.

### U4 Tool updates ride the latest real card

Today `pushProactiveSuggestions` (`frontend/src/cockpit/assist/uim/bridge.ts`)
sends only new or changed guidances and executions; when executions change
with no new guidance, the adapter attaches them to a synthetic guidance
titled "Tools" (`middleware/client/src/uim/analyze-content-adapter.ts:270`).

Change: when `filteredGuidances` is empty and any execution is new or
changed, the bridge includes the most recent real guidance
(`assist.guidances.at(-1)`) as the carrier, with only the new executions,
and marks it pushed. The adapter's synthetic guidance remains for a state
with no guidance at all (first seconds of a call), which the live path never
reaches after turn one.

### U5 Voice comparison and rows

Deliverables, no code:

- `docs/voice-source-comparison.md`: a file-by-file comparison of
  `middleware/relay/src/aa_companion_relay/media/` and `frontend/src/media/`
  against `backend/media/` and `frontend/src/media/` in the pilot repository
  at its current commit (the pilot's source is no longer vendored here;
  compare against its own checkout), listing what the pilot
  has that this repo lacks, what drifted, and which tests exist on each side.
- A `V` group in `provider-contract.md` (what Dialogflow's BiDi audio does,
  evidence class per row), `relay-requirements.md`, and
  `frontend-requirements.md`, seeded from the comparison and the pilot's
  test names. `REQ-V1` and `REQ-V1-f` become the group's first rows.
- A roadmap entry `voice-turn-up` at stage `captured` with the comparison as
  its input.

### U6 Module drift check

- `docs/reference/google-ui-modules/module-pins.json`: `{ "common": {url, sha256, qaDate},
  "companion": {url, sha256, qaDate} }` for
  `https://www.gstatic.com/agent-assist-ui-modules/v1/common.js` and
  `.../companion_agent.js`, recorded from the builds probed on 2026-09-05.
- `scripts/module-drift.py` (uv, stdlib only): fetch both, hash, compare;
  exit 0 on match; on mismatch print the changed files and run
  `frontend/src/live-acceptance/module-probes.spec.ts`, then exit 2 with the
  probe results. `make module-drift` wraps it. `--update` rewrites the pins
  after a green probe run.
- `module-probes.spec.ts` (Playwright, headless, no provider, no relay):
  mounts `<agent-assist-companion-agent>` in a static page with a fake bus
  and reproduces the five live probes as assertions: Tool history reads only
  the last guidance (UIM-69); rows keyed by `answerRecord` (UIM-73); a call
  without `toolCallResult` shows Run and is absent from history (UIM-73); Run
  dispatches `tool-action-requested` with `suggestionInput` (D3); the prompt
  slot is `.initial-screen .suggestions-list` (UIM-32). Each assertion names
  the `provider-contract.md` row it guards, so the output reads as "these
  rows no longer hold".
- Schedule: a `launchd` plist under `scripts/launchd/` for the demo laptop
  and a GitHub Actions workflow file for when the repo has CI; both run
  `make module-drift` daily and keep the last report in `docs/module-drift/`.
- Seat badge: `UimAssistPanel` fetches `common.js` at boot (same URL the
  script tag uses), hashes it, and shows "module: QA'd build <qaDate>" or
  "module: unverified build" in the panel header. If the fetch is blocked by
  CORS, the badge reads "module: not checked" and the reason is logged;
  this is the one accepted degradation.

### U7 End on the summary

Today `endCall` (`useRoomEntry.ts:773`) posts action `end`; the seat's
session loses `activeCallId` and the cockpit unmounts to the lobby. The kit
summary route already accepts a completed call (`allow_post_call=True`,
`middleware/relay/src/aa_companion_relay/kit/service.py:291,440`).

Change:

- The relay keeps the completed call bound to both sessions until the agent
  posts action `reset` or leaves; `activeCallId` stays set with
  `state: complete`. The caller's seat treats `complete` as "conversation
  ended" rather than "no call".
- Agent seat: on `complete`, `PairedCallExperience` keeps the cockpit
  mounted read-only (composer hidden, End replaced by **Done**), opens the
  assist panel's Summary tab, and highlights **Generate summary** until
  `assist.summary` exists. When a summary arrives and its operation reads
  `completed`, a dialog "Summary saved. Return to the lobby?" offers **Done**
  (posts `reset`, then the seat returns to the lobby) and **Stay**. Tool
  history remains browsable.
- Caller seat: on `complete` the transcript shows one closing line, "Thanks,
  this conversation has ended", and the seat returns to the brief on the
  next poll.
- Verification must confirm the kit stream and summary route stay authorized
  for a `complete` call until `reset`; if they do not, the relay change is
  the first task of the unit.

### Schemas

Additive only.

```text
CallLifecycleSettings   + deadline_warning_seconds: int (300, 30..900)
                        + extend_call_seconds: int (900, 60..3600)
                        + max_extensions: int (2, 0..5)
CallRecord / CallResponse
                        + extensions: int = 0
                        + deadline_warned_at: datetime | None
                        + deadline_at: datetime | None      (response only, derived)
                        + extensions_left: int | None       (response only, derived)
                        + end_reason: "agent" | "caller" | "deadline" | None
ConversationStateEventPayload
                        + deadline_at: datetime | None
                        + extensions_left: int | None
                        + end_reason: str | None
CompanionStatusEventPayload   codes PROVIDER_RETRYING, PROVIDER_DELIVERY_FAILED (existing states)
DemoPack                + examplePrompts: [string, string, string]
docs/reference/google-ui-modules/module-pins.json   new file
```

### Endpoints

| Endpoint | Method | Request | Response | What it does |
|---|---|---|---|---|
| `/api/v1/calls/{id}` | POST | `{action: "extend", idempotencyKey}` + controller headers | `CallResponse` with `deadlineAt`, `extensionsLeft` | Moves the deadline by `extend_call_seconds`, once per key |
| `/api/v1/calls/{id}/messages/{messageId}/retry` | POST | controller headers (agent) | `202` | Re-dispatches an undelivered caller turn to the provider |

### Errors

| Condition | Status | Body |
|---|---|---|
| Extend with no extensions left | 409 | `EXTENSIONS_EXHAUSTED` |
| Extend on a call that is not active | 409 | `CALL_NOT_ACTIVE` |
| Retry of a turn that is not failed | 409 | `MESSAGE_NOT_FAILED` |

## Invariants

1. No new `companion_event_v1` kind; every wire change is an optional field
   or an existing status code space (`docs/reference/event-contract.md`).
2. Provider resource names, raw arguments, and raw results never reach a
   browser (G2); the module drift probes run against a fake bus, not a live
   conversation.
3. The caller seat never renders assistant health: no failed bubble, no
   retry, no banner.
4. A deadline completion is a completion: `state: complete`,
   `failure_code: None`, summary available.
5. The host owns the prompt copy; the module's own prompts are never shown,
   and a missing slot is surfaced, not silently tolerated.
6. Google's bundle is fetched, never vendored; `module-pins.json` records
   what was QA'd, not what is served.

## Verification

| Claim | Proof method and target |
|---|---|
| Warning fires once at the threshold and once after each extend; cap ends as `complete` with `end_reason: deadline` | `middleware/relay/tests/test_call_deadline_monitor.py` (new cases with a short `max_call_seconds`) |
| `extend` is idempotent and refuses past `max_extensions` | `middleware/relay/tests/test_call_routes.py::test_extend_*` |
| Both seats show the countdown; agent's Extend moves it; caller has no button | `frontend/src/hosts/paired/PairedCallExperience.test.tsx` |
| Cap reached live: both seats stay in the call until the deadline, then land on the wrap-up, not the lobby | live two-browser run with `[limits] max_call_seconds = 120` |
| Caller turn commits and stays delivered through a provider 503; agent sees catching-up then retry; caller sees nothing | `middleware/relay/tests/test_paired_messages.py` (fake provider failing twice, then three times) and `PairedCallExperience.test.tsx` |
| Host prompts render, Google's do not, a click asks through `/kit/inquiry` | `UimAssistPanel.test.ts`, `bridge.test.ts`, and a live check that the three tiles appear on View 2 with the pack's copy |
| No synthetic Tools card on the live path | `bridge.test.ts` (executions change with no new guidance → carrier is the latest real guidance) and a live confirm on View 2 |
| Voice comparison names every file on both sides and every test | review of `docs/voice-source-comparison.md` against `find` output from both trees |
| Drift script exits 0 on the pinned hashes, 2 with probe output on a changed bundle | `repo-tooling/distribution/tests/test_module_drift.py` (stub fetch) and one run against the live URL |
| The five module probes pass on the pinned build | `make module-drift` on the demo laptop |
| Seat badge reads "QA'd build" on the pinned bundle | live check on View 2; **not verified** if gstatic blocks the fetch, badge reads "not checked" |
| After End the agent sees the Summary tab, the saved-summary prompt, and Done returns to the lobby; the caller sees the closing line | `PairedCallExperience.test.tsx` and a live two-browser run ending with a generated summary |
| Kit stream and summary route stay authorized for a `complete` call until `reset` | `middleware/relay/tests/test_kit_summary_feedback.py` (post-call case with a still-bound session) |

Run before candidate review:

```bash
make test
make backend-lint backend-typecheck frontend-lint frontend-typecheck kit-typecheck
make repo-check
make acceptance-hermetic-text
make module-drift
```
