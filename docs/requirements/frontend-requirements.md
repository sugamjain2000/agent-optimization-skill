# Frontend requirements

For shared cockpit layout and interaction decisions, use the
[cockpit presentation contract](cockpit-presentation.md).

What the TypeScript client kit and the React hosts do with the gateway's
promises — the seams `docs/requirements/register-history.md` cited as `companion-kit/src/*`
and `frontend/src/*`. The kit is consumed by other repos, so every row
carries an **Owner**: `client` (the kit at `middleware/client/src/`, tests at
`middleware/client/tests/`, published as `@gecx/companion-kit`) or `host` (the React hosts at
`frontend/src/...`, which import the kit) — or both, where the source row's
own "Owner clauses" named both.

This is a split of `docs/requirements/register-history.md`. Original REQ ids are kept. A row
whose text mixed a gateway/contract fact with a client or host obligation was
split at the source; the other half lives in `provider-contract.md` or
`gateway-requirements.md` under the bare `REQ-xx`, and this half is `REQ-xx-f`
here. A row with no split (its id appears nowhere else) keeps its bare id.

**Status** vocabulary is `docs/requirements/register-history.md`'s own, unchanged: **Verified**
(reproduced live — several rows below are "live only, no unit coverage",
which `docs/requirements/register-history.md` itself still called Verified), **Corrected**,
**Built**, **Not built**. No row's status is raised past what its own
evidence supports.

The [requirements index](README.md) identifies each register’s owner. Current
status and evidence remain in the individual rows below.

**How to trace a failure**: start from what the caller or agent actually saw
break on screen, find the row here whose **Behaviour** names that surface,
check its **Owner** (a client bug ships to every consumer of `@gecx/companion-kit`;
a host bug is local to this repo's `frontend/`), follow **Contract** to the
`gateway-requirements.md` row that produces the data it renders, and from
there to the `provider-contract.md` row underneath. A row with no host or
client test cited (see *Known but untested*) is exactly the kind of gap that
turns into a live-only surprise the way `REQ-C6a`'s UIM-71 gaps did.

---

## B · Conversation behaviour

**REQ-B6-f** (host/client clauses of `REQ-B6`; gateway clause in
`gateway-requirements.md` `REQ-B6-r`) · Built 2026-09-05 · Owner: client, host
- **client** reducer SHALL treat an empty `guidances` list as a no-op and
  remove a card only on same-`contentId` replacement or client reset.
  (`companion-kit/tests/reducer.test.ts:121,158`)
- **host** UIM bridge SHALL re-dispatch the full accumulated guidance set on
  every push so the module's own list never shrinks. (no test)
*Rationale:* `provider-contract.md` `REQ-B5` makes empty turns routine;
clearing on empty makes cards vanish mid-call.
*Live 2026-09-05:* seven caller turns in one call; two turns produced a
message event and no guidance, and View 1 kept all six guidance cards plus
the gate card through both — 20 events, no card lost.
*Contract:* `gateway-requirements.md` `REQ-B6-r`.

**REQ-B6b-f** · Built 2026-09-07 · Owner: host
**WHEN** the gateway upserts a proactive card whose title matches a card
already shown, the host SHALL fold it into that card — newest content,
last non-empty suggested reply, tool executions at latest state — and mark
the update count, rather than adding a second card.
*Rationale:* the provider re-emits every contributing card as a new
`proactive_guidance` surface on a tool-running caller turn, each with a
fresh `guidanceId` but the same `title` — `REQ-B6-f`'s accumulate rule
would otherwise stack them as duplicates a caller-facing agent has to
notice and dismiss on their own.
*Evidence:* `frontend/src/cockpit/assist/proactive/foldGuidanceFeed.test.ts`,
`frontend/src/cockpit/assist/proactive/ProactiveFeed.test.tsx`; UAT run 3
2026-09-07 showed four same-title copies before this.
*Contract:* `provider-contract.md`
`provider-reissues-every-contributing-guidance-card-on-tool-turns`
(UIM-74, UIM-78).

## C · Tool execution

**REQ-C5-f** (client/host clauses of `REQ-C5`; gateway clause in
`gateway-requirements.md` `REQ-C5-r`) · Verified (live 2026-09-05) · Owner: client, host
- **client** reducer SHALL upsert `toolExecutions` by `executionId`.
  (`companion-kit/tests/reducer.test.ts:295`)
- **host** UIM bridge SHALL push each execution to the module once per state
  and ride new executions on the last guidance.
  (`frontend/src/cockpit/assist/uim/bridge.test.ts:193,208,241`)
*Live gap found first (UIM-66):* the Google module keeps its own Tool
history and appends every tool call it is sent, and the bridge re-sent all
executions on every state change — eleven rows for one live call.
*Live 2026-09-05 after the fix:* the bridge pushes each execution once per
state, riding it on the last guidance because the module's Tool history
reads only that one (UIM-69); a fresh call with two distinct
`get_member_context` executions showed exactly two rows on View 2; a reload
repopulated history from replayed state without duplicates (UIM-70).
*Contract:* `gateway-requirements.md` `REQ-C5-r`;
`provider-contract.md` `module-keeps-its-own-unbounded-tool-history` (UIM-66),
`module-tool-history-reads-last-guidance-only` (UIM-69),
`module-tool-history-keyed-by-answer-record-needs-a-result` (UIM-73),
`provider-reattaches-tool-call-frozen-at-original-state` (UIM-74).

**REQ-C5b-f** · Not built · Owner: host
**WHEN** a tool execution changes state and no new guidance arrived with
it, the bridge SHALL re-send the most recent real guidance card carrying
that tool call, and SHALL NOT synthesise a "Tools" card.
*Decision 2026-09-06 (Bobby, grill-me):* the tool appears under the card it
belongs to; the module reads tool calls only off a guidance (UIM-69), so a
card is required — it must be a real one.
*Depends on:* `REQ-C5-f`; `provider-contract.md` UIM-69.

**REQ-C7-f** (host clause of `REQ-C7`; gateway clause in
`gateway-requirements.md` `REQ-C7-r`) · Built · Owner: host
Tool history SHALL render `tool.execution` records deduplicated by
`executionId`, latest state winning — the same dedup `REQ-C5-f` builds.
*Evidence:* covered by the `REQ-C5-f` test citations above; no test isolates
the render path itself from the dedup it depends on (see *Known but
untested*).
*Contract:* `provider-contract.md` `module-tool-history-mislabels-errors-as-success`
(UIM-55) — the module's own "Success" label on an errored call is not
something this repo's rendering can correct.

## D · Widget rendering

**REQ-D1-f** (host clause of `REQ-D1`; contract:
`provider-contract.md` `REQ-D1`) · Verified · Owner: host
The portal SHALL dispatch module events on `window._uiModuleEventTarget`,
and IF that target is absent when the panel bootstraps, THEN the frontend
SHALL throw rather than dispatch into nothing.
*Evidence:* `frontend/src/cockpit/assist/uim/UimAssistPanel.test.ts` (throws
without the bus; dispatches `conversation-initialized` under the exact
per-call name), `frontend/src/cockpit/assist/uim/bridge.test.ts` (every push
goes to the bus it is handed).
*Contract:* `provider-contract.md` `REQ-D1` (events dispatched anywhere else
are ignored in complete silence — the provider observation this throw
guards against).

**REQ-D3-f** (client/host clauses of `REQ-D3`; contract:
`provider-contract.md` `REQ-D3`) · Verified (live 2026-09-05) · Owner: client, host
The client SHALL synthesise a stable per-(conversation, sequence)
`answerRecord` for every module suggestion that arrives without one.
*Evidence:* `companion-kit/src/uim/analyze-content-adapter.ts:45,242,307`.
IF the module emits a confirm for a synthesised record, THEN the host bridge
needs to route it to `/api/v1/kit/gate` by `executionId` rather than to the
module's own connector (UIM-68) — that routing is now built: the module's
Run button dispatches `tool-action-requested` with the tool's `answerRecord`;
the bridge recovers the execution id from the per-execution record it
minted and calls the cockpit's gate action
(`frontend/src/cockpit/assist/uim/bridge.ts` `listenForModuleToolActions`,
`bridge.test.ts`).
*Live 2026-09-05:* Run on View 2's `order_new_card` card → `POST
/api/v1/kit/gate 200` → `RUNNING` (seq 7) → `COMPLETED` (seq 8); the card
cleared and Tool history showed the completed row. UIM-68 closed.
*Contract:* `provider-contract.md` `REQ-D3`
(`suggestion-requires-non-empty-answer-record`, UIM-30).

**REQ-D4-f** (client clause of `REQ-D4`; gateway clause in
`gateway-requirements.md` `REQ-D4-r`) · Not built · Owner: client
The client's UIM adapter SHALL render both `tool_description` and
`parameter_summary` on every `tool_execution`.
*Evidence:* the gateway side is measured (`gateway-requirements.md`'s
`REQ-D4-r`); no client-side test names the adapter actually drawing these
two fields — see *Known but untested*.

**REQ-D5** · Built · Owner: client
The client's UIM adapter output SHALL validate against the module's
declared field set before dispatch, and a field the module does not declare
SHALL fail the adapter's unit test.
*Impact:* today a misspelled field is indistinguishable from a backend that
returned nothing — the deserialiser discards an undeclared field silently
and the component renders empty.
*Built 2026-09-05:* `companion-kit/src/uim/module-fields.ts` is the declared
field tree traced node by node from `docs/reference/google-ui-modules/` (`shape-reference.md`
authoritative on conflict), and `undeclaredFieldPaths()` names any field the
module does not declare; `companion-kit/tests/uim-module-fields.test.ts`
proves the proactive and reactive adapter paths emit nothing undeclared and
that a misspelled field is caught by its dotted path. Audit found no
undeclared field in the adapter today.
*Contract:* `provider-contract.md` `unknown-fields-are-silently-dropped-by-the-deserialiser`
(UIM-27) — the failure mode this row exists to catch before it ships.

**REQ-D9** · Built · Owner: host
The frontend UIM bridge SHALL derive the module's conversation name from the
call id and never the provider name, push each execution once per state,
ride a new execution on the last guidance, and reset its dedup memo only on
a fresh bus (module remount).
*Evidence:* `frontend/src/cockpit/assist/uim/bridge.test.ts:76` (conversation
name derived from call id, never the provider's), `:193,208,241` (once per
state, rides last guidance — UIM-69/70), `:280,294` (fresh bus starts memo
empty; reset resends what the module may have missed).
*Contract:* `provider-contract.md` `module-keeps-its-own-unbounded-tool-history`
(UIM-66), `provider-reattaches-tool-call-frozen-at-original-state` (UIM-74).

## E · Workflow

**REQ-E2-f** (client/host clauses of `REQ-E2`; gateway clause in
`gateway-requirements.md` `REQ-E2-r`) · Verified (live 2026-09-05) · Owner: client, host
- **client** reducer SHALL reconcile `workflow_state` snapshots into
  `state.workflow`. (`companion-kit/src/core/reducer.ts:48`)
- **host** native panel SHALL render the stepper; the UIM adapter SHALL project
  workflow state through the module’s documented `workflowState` surface when
  that view selects the workflow. Origin remains the gateway, not the provider.
*Live 2026-09-05:* the native panel rendered **Claim Documentation SOP
1/3** with `rejection_reason: itemized receipt required` captured from the
caller's own words, and the module's guidance reported the blocked advance
before it. That run did not prove module workflow rendering. The earlier
“module has no surface” clause was incorrect: [saved module proof](../reference/google-ui-modules/ui-module-payloads.md)
records a rendered workflow panel on 2026-09-03, and
[the module schema](../reference/google-ui-modules/workflows.md) defines its step/variable fields.
*Contract:* `gateway-requirements.md` `REQ-E2-r`.

**REQ-E3-f** (client/host clauses of `REQ-E3`; gateway clause in
`gateway-requirements.md` `REQ-E3-r`) · Built · Owner: client, host
- **client** SHALL expose `captureWorkflowStep(workflowRef, stepId, key?,
  value?)`, posting to the Kit's `workflow-capture` route with the client's
  own replay cursor, and SHALL resolve to one camelCase
  `WorkflowCaptureResult` whether the BFF answers camelCase or the companion
  tools' snake_case `workflow_tool_result_v1`.
  (`middleware/client/src/core/client.ts`, `.../core/types.ts`)
- **host** `onCaptureVariable` SHALL round-trip a captured SOP variable
  through that method against the running workflow's own `workflowId`, and
  SHALL report through the host's notice seam when no workflow is running or
  the capture fails — never write it to a client-local blackboard instead.
  (`frontend/src/state/kitActions.ts`)
*Test:* `middleware/client/tests/client-workflow-capture.test.ts` (10 tests,
including `normalizes the pilot BFF snake_case ack into the same camelCase
result` and `carries a blocked capture and its validation error from either
wire shape`); `frontend/src/state/kitActions.test.ts` (`captures against the
running workflow's own wire id`, `reports instead of capturing when no
workflow is running`, `reports a failed capture through the host's notice
surface`, `never rejects into the caller: a capture failure stays a reported
notice`); `frontend/src/hosts/catalog/scenarioActions.test.tsx` (`workflow
capture submits through the kit's workflow-capture route`).
*Known gap:* the live console host
(`frontend/src/hosts/console/useLiveConsole.ts`) builds its own action map
and still maps `onCaptureVariable` to `client.updateBlackboard`; only the
shared `buildKitActions` seam (catalog and director) is migrated. No live
run yet.
*Contract:* `gateway-requirements.md` `REQ-E3-r`.

## G · Portal

**REQ-G3** · Verified (live only, no unit coverage) · Owner: host
The agent seat SHALL render Google's out-of-the-box companion widget in
place of the native assist panel.
*Test:* 2026-09-05, two browsers — caller in Chrome on `join.html`, agent in
a second browser on `join-uim.html` — against profile 2 with Pub/Sub pull
ingest, no tunnel. *Evidence:* the module mounted in the cockpit's
`assistPanel` slot and filled from the real companion: "Declined card: get
the facts first" after turn 1, "Wrap-up: summarize" after the wrap-up turn.
Zero backend or frontend errors across the run.

**REQ-G4-f** (host/client clauses of `REQ-G4`; gateway clause in
`gateway-requirements.md` `REQ-G4-r`) · Verified (live 2026-09-05) · Owner: client, host
- **host** bridge SHALL intercept `analyze-content-requested` carrying
  `companionQuery`, call `ask()` once, and reuse the module's nonce for the
  answer. (`bridge.test.ts:94,143`)
- **client** SHALL POST `/api/v1/kit/inquiry` with a client-generated
  `inquiryId` and reconcile the echo by id. (`companion-kit/tests/reducer.test.ts:636`)
*Evidence (live, before the fix):* Send produced no request and no answer —
the module's connector threw `Uncaught Error: Invalid conversation ID`
because its conversation was bootstrapped synthetically rather than from the
real call (`provider-contract.md` `module-composer-requires-a-real-connector-conversation`,
UIM-54).
*Live 2026-09-05 after the fix:* a question typed into the module's own
composer produced exactly one `POST /api/v1/kit/inquiry 202` and a grounded
answer rendered under the same question bubble. The connector still logs its
own `Invalid conversation ID` once per question — harmless, no request
leaves the page (UIM-68).
*Contract:* `gateway-requirements.md` `REQ-G4-r`.

**REQ-G6** · Verified (live 2026-09-05) · Owner: host
WHEN a seat's tab regains visibility or focus, the portal SHALL renew its
controller lease immediately, and IF a user action fails on a stale lease
that no other tab has claimed, THEN it SHALL reclaim once and retry that
same request before surfacing a conflict.
*Evidence:* UIM-61 reproduced live (hidden Chrome tab, 5+ minutes). Fix in
`frontend/src/hosts/paired/useRoomEntry.ts` /
`frontend/src/hosts/paired/usePairedConversation.ts`; three vitest cases
cover the renew-on-visible, the single transparent retry, and a second
conflict surfacing without a loop. *Live:* Caller tab hidden ~12 minutes
mid-call, then one send → a single `POST …/messages 201`, no "Retry
message"; two poll GETs 409'd on the stale epoch and recovered on the next
renew.

**REQ-G7-f** (host clause of `REQ-G7`, misplaced under Group B in
`docs/requirements/register-history.md`; gateway clause in `gateway-requirements.md`
`REQ-G7-r`) · Verified · Owner: host
The frontend SHALL keep heartbeating while `reserved`/`active` and run one
catch-up heartbeat when the offer poll returns nothing while local presence
is `reserved`.
*Evidence:* `frontend/src/hosts/paired/RoomPreview.test.tsx:250,296,345`.
*Live 2026-09-05:* a reload of either seat keeps the seat (UIM-67 —
controller id persisted per tab, reclaims its own lapsed lease before
showing Tab Recovery); caller started, nobody accepted for 90 s, and the
Agent seat read "Waiting for a Caller" on its own — needed both this and
`gateway-requirements.md`'s `REQ-G7-r` half.

**REQ-G8-f** (frontend behaviour named by `gateway-requirements.md`
`REQ-G8`, no dedicated test) · Verified (live only, no unit coverage) · Owner: host
WHEN the gateway closes admission with `CALL_DURATION_EXCEEDED`, the frontend
SHALL return both seats to the lobby (Agent to "Availability not set",
Caller to the brief) and accept the next call normally.
*Evidence:* two demo calls ran to the deadline, 2026-09-05; both seats
returned to the lobby on their own and the next call was acceptable. No
frontend test asserts this transition — see *Known but untested*.

**REQ-G8b-f** · Not built · Owner: host
**WHEN** the gateway emits a deadline notice, both seats SHALL show a countdown
banner ("This call ends in N minutes") and the agent seat SHALL offer
**Extend 15 minutes** until `max_extensions` is spent; **WHEN** the call
ends at the cap, the agent seat SHALL land on the summary, not the lobby.
*Decision 2026-09-06 (Bobby, grill-me):* see `gateway-requirements.md` `REQ-G8b`.
*Depends on:* `REQ-G8b`.

**REQ-G17-f** · Not built · Owner: host
**WHEN** the agent ends the call, the agent seat SHALL stay in the cockpit,
steer the agent to the reactive panel's Summary tab (open it, highlight
Generate summary), and **WHEN** a summary has been generated and saved,
SHALL offer "Return to lobby" as a prompt rather than dropping the seat on
its own; the caller seat SHALL show a short end-of-conversation line and
return to its brief.
*Decision 2026-09-06 (Bobby, grill-me):* the summary is the wrap-up; the
lobby comes after it, by choice.
*Depends on:* `gateway-requirements.md` `REQ-G12` (post-call summary stays
available to the agent), `REQ-I12b`.

**REQ-G9b-f** · Not built · Owner: host
**WHILE** the gateway reports `companion_status unavailable`, the agent seat
SHALL show a small "Agent Assist is catching up" banner and keep every
existing card; **WHEN** it reports `failed`, the banner SHALL carry the
retry; the caller seat SHALL render nothing for either.
*Decision 2026-09-06 (Bobby, grill-me):* see `gateway-requirements.md` `REQ-G9b`.
*Depends on:* `REQ-G9b`.

**REQ-V1-f** · Not built · Owner: host
The caller and agent seats SHALL offer Start/Accept voice call with the
pilot's media controls (mute, reconnect, enable audio) when `features.voice`
is on.
*Decision 2026-09-06 (Bobby, grill-me):* see `gateway-requirements.md` `REQ-V1`.
*Evidence:* `frontend/src/media/` and `CallControls` carry the pilot's
controls; the lobby currently reads "Voice controls are not available".

**REQ-G10** · Verified (live 2026-09-05) · Owner: host
WHEN a seat's page reloads, the portal SHALL let that tab reclaim its own
lapsed controller lease rather than routing it to Tab Recovery.
*Evidence:* UIM-67 — the controller id is persisted per tab; on load the
client reclaims its own lapsed lease before showing Tab Recovery, because
the server otherwise reports "not this tab" for any expired lease.
Reproduced live: reload on both views keeps the seat. Test coverage:
`frontend/src/hosts/paired/PairedCallExperience.test.tsx:565,582`.

**REQ-G11-f** (frontend behaviour named by `gateway-requirements.md`
`REQ-G11`, no dedicated test) · Verified (live only, no unit coverage) · Owner: host
WHEN the agent submits a question through the native panel's own composer,
the composer SHALL submit on its send button.
*Live 2026-09-05:* "What documentation does this member need..." typed into
View 1's composer produced `operator.inquiry` (seq 5) through
`operation.update completed` and a grounded answer. The pane's synthetic
Enter did not submit — a tooling artefact until a human keyboard says
otherwise, not a frontend defect. No frontend unit test names the composer's
submit behaviour — see *Known but untested*.

**REQ-G12-f** (frontend behaviour named by `gateway-requirements.md`
`REQ-G12`, no dedicated test) · Verified (live only, no unit coverage) · Owner: host
WHEN the gateway delivers a `summary` surface, the Summary tab SHALL render
its sections.
*Live 2026-09-05:* Generate summary on View 1 rendered SITUATION / ACTION /
RESOLUTION / CUSTOMER SATISFACTION / ENTITIES. No frontend unit test names
this render path — see *Known but untested*.

**REQ-G15** · Not built · Owner: host
WHILE preparing for a demo, the operator SHALL check that the module's
example prompts are hidden and the module bundle version is the one QA'd.
*Why:* Google hardcodes three billing-sample example prompts in the
reactive composer, suppressed only by a CSS rule on `.suggestion-subtitle`
(`provider-contract.md` `module-example-prompts-and-cdn-path-are-unpinned`,
UIM-32, UIM-34) — if Google renames the class the rule fails silently and
their copy reappears; the module's CDN path is a live path Google deploys
to at will, not a frozen pin.
*Evidence:* no check script exists —
`frontend/src/cockpit/assist/uim/UimAssistPanel.tsx:25` hardcodes
`CDN = "https://www.gstatic.com/agent-assist-ui-modules/v1"` with no version
pin, and nothing verifies the CSS suppression still matches a live class
name before a demo.
*Decision 2026-09-06 (Bobby, grill-me):* the module is an unpinned gstatic
bundle that will change often; be durable against that and proactive about
it. Shape: (1) `make module-drift` fetches the bundle, compares its hash to
the QA'd one recorded in the repo, and on change runs the module probe
suite — the live probes that established UIM-69/73/74 and the
`tool-action-requested` shape, plus the prompt-slot selector — headless
against the new build, reporting which `provider-contract.md` rows (evidence
class *library types* and *probe*) no longer hold; (2) the same check runs on
a schedule (CI cron or a local launchd job) and opens a report, so drift is
found before a demo, not on stage; (3) the agent seat shows a small badge
from the boot-time check ("module: QA'd build" or a warning). Pinning or
vendoring the bundle is rejected — Google's updates are the point.
**REQ-G16-f** · Not built · Owner: host
**WHEN** the module's reactive composer shows its initial screen, the host
SHALL hide Google's three example prompts (UIM-32) and render three prompts
of its own from the demo pack in the same slot (same pattern as the native
panel's welcome tiles); **IF** the module's prompt container cannot be
found, **THEN** the host SHALL surface that on the seat rather than fall
back to Google's copy.
*Decision 2026-09-06 (Bobby, grill-me):* replace with our own prompts; we
own the copy, so a Google class rename cannot put billing samples in front
of a healthcare prospect.
*Depends on:* `provider-contract.md` UIM-32 (prompts are a module-scope
constant, reachable through no attribute or event).

## I · Reactive-only copilot

**REQ-I11b** · Verified (built and live 2026-09-05) · Owner: host
WHEN a `companion_message` asserts an action and carries no
`toolExecutions`, the frontend SHALL mark the answer "unverified" next to
the text.
*Evidence:* every companion answer in the native panel carries a provenance
footer — "Grounded by <tools>", "Sources: N", or "Answered without a tool or
source" (`frontend/src/cockpit/assist/reactive/AnswerProvenance.tsx`,
`AnswerProvenance.test.tsx`, five cases). Display names only
(`gateway-requirements.md`'s G2 masking discipline, `REQ-D4-r`).
*Live:* View 1's answer to a reinstatement-process question rendered
"Grounded by optum_financial_policy_search" beneath the text.
*Contract:* `provider-contract.md` `REQ-I11` (a tool error can produce a
fabricated explanation — the reason answer text must never be trusted
un-reconciled).

## J · Security and delivery

**REQ-J4-f** (host clause of `REQ-J4`; gateway clause in
`gateway-requirements.md` `REQ-J4-r`) · Built · Owner: host
The caller host SHALL discard a leaked agent-only event even on replay.
*Evidence:* `frontend/src/hosts/paired/PairedCallExperience.test.tsx:424`
"Caller discards Agent-only assistance even if it appears in a replay
response."
*Contract:* `gateway-requirements.md` `REQ-J4-r`.

**REQ-J5-f** (client clause of `REQ-J5`; gateway clause in
`gateway-requirements.md` `REQ-J5-r`) · Built · Owner: client
The client SHALL dedupe by `eventId` and reject a stale out-of-order
`sequence`.
*Evidence:* `companion-kit/tests/reducer.test.ts:23` (eventId dedupe), `:52`
(stale out-of-order sequence rejected).
*Contract:* `gateway-requirements.md` `REQ-J5-r`.

---

## Runtime mode lifecycle

The console host owns transitions between runtimes. Replay functionality and
its completion status remain in the separate [Replay register](companion-replay.md).
The original split counts above exclude this additional host requirement.

**active-live-transition** · Verified · Owner: host

**IF** a live conversation is active when an operator requests Replay, **THEN**
Demo Console SHALL prevent that mode change until the live conversation has
ended through its existing lifecycle.

*Evidence:* Console host and microphone-resource unit tests plus two hermetic
presenter text/voice browser tests passed. Replay stays disabled while the call
or its resources are held and becomes available after End and track release.
These host lifecycle checks do not establish real-provider voice quality.

## Known but untested

- **REQ-D4-f** — the gateway's projection (`REQ-D4-r`) is tested; nothing on
  the client side asserts the adapter actually renders `tool_description`
  and `parameter_summary` once they arrive. This is the single largest gap
  in this register: a gateway regression here would show as a silently blank
  field, not a failing client test.
- **REQ-C7-f** — Tool history's render path shares its dedup test with
  `REQ-C5-f`; no test isolates rendering itself from the upsert it depends
  on.
- **REQ-G8-f, REQ-G11-f, REQ-G12-f** — all three are Verified only by a
  live 2026-09-05 run; none has a frontend unit test. `docs/reference/qa-log.md`'s own
  method note ("an answer is a hypothesis until it is reproduced live")
  cuts both ways here — these were reproduced live, but a regression would
  need a second live run to catch, not a `make check`.
- **REQ-G1, REQ-G2** (`gateway-requirements.md`) — no frontend test covers the
  seat-claiming UI (`join.html`/`join-uim.html`) or the caller seat's poll
  loop specifically; both are exercised only as a side effect of the G3/G4
  live runs above.
- **REQ-G15** — Not built. The only gate today is a hardcoded CDN constant
  and an unverified CSS rule; there is no pre-demo check script at all.
- **assistant-ui / module version pins** — unlike `cxas-session`'s frontend
  register, this repo's widget is Google's own `<agent-assist-companion-agent>`
  element, not a first-party binding; there is no equivalent "boundary gate"
  here, and `REQ-G15` is the closest thing to one — it is Not built.

## Adding a row

State the client's or host's obligation in one EARS sentence, its Owner
(`client`, `host`, or both — matching the source row's own "Owner clauses"
where it had them), the file under `middleware/client/src/...` or
`frontend/src/...` and the test that proves it (or say "no test" / "live
only, no unit coverage" — `docs/requirements/register-history.md` itself accepted that bar).
Where the row rests on a gateway or contract fact, name it under **Contract**.
Never raise Status past what the evidence proves.

## Native assistance renderer

Built and fixture-verified September 14, 2026. Implementation and evidence are tracked in
[the current run](../../.adlc/work/uim-default-renderer/BUILD.md); provider-backed
execution remains a separate live check. These rows describe integration, while
the cockpit presentation contract continues to own layout.

| ID | Owner | Required behavior |
|---|---|---|
| UIM-DEFAULT-01 | host | Default this Console build to Google UI Modules through `assist_view`; retain the renderer switch and mount one assistance renderer at a time. Switching preserves the call, transcript and drafts. |
| UIM-DEFAULT-02 | host | Suggested replies stage into the agent composer for review in both renderers. Sending remains an explicit human action; insertion is unavailable when the mode has no text composer. |
| UIM-DEFAULT-03 | client, host | Feed the module actual conversation messages and metadata, route its Summary action through the owning host, and render returned summary sections. |
| UIM-DEFAULT-04 | client, host | Show only server-declared editable tool fields; forward reviewed values unchanged, keep submission pending until it settles, and distinguish failure from success with the supplied receipt. Native Reject remains unavailable. |
| UIM-DEFAULT-05 | client, host | Persist light/dark/system selection, default light, and synchronize live and Replay native modules while preserving inquiry drafts and selected tabs. |
| UIM-DEFAULT-06 | client, host | Keep native mounting, event translation, compatibility adapters and disposal in the Kit. An assistance failure leaves call controls and the human transcript usable. Recorded playback never invokes live actions. |


## Kit lifecycle reliability

| ID | Required behavior |
|---|---|
| KIT-LIFE-01 | Discard another conversation's events before host callbacks. Disconnect/reset cancels pending local inquiry/summary requests and mock timers; late responses cannot change the new state. |
| KIT-LIFE-02 | Track inquiry/summary acceptance and completion separately. Bound waiting operations to 40 seconds from first observation without extending the deadline on repeated events or late acceptance. One completion must not clear another operation's pending state. |
| KIT-LIFE-03 | Late submitted/waiting updates cannot reopen terminal operations. Preserve an answer already received when its HTTP request subsequently fails. |
| KIT-LIFE-04 | Refuse duplicate SDK gate submissions, including repeated pending telemetry. Failed submission restores only that gate's pending status; newer tool results, other gates and reset state survive. |

These client/contract behaviors are exercised by `middleware/client/tests/client.test.ts`
and `client-races.test.ts`; they do not claim server-side cancellation.


## Presenter voice

| ID | Required behavior |
|---|---|
| VOICE-01 | Show provisional speech per speaker using the normal transcript bubbles; settle by server transcript identity, never matching text. Only durable turns enter Companion and recordings. Clear drafts when media ownership ends or reconnects. |
| VOICE-02 | The presenter mic is a latched three-position route — Caller, Muted, Agent — one microphone to at most one leg at a time. Muted releases the active leg immediately, including pending routing acknowledgements; switching legs releases the current leg before acquiring the next. The route survives until the presenter changes it; window blur and hidden visibility release it as a safety fence. Call controls show no separate presenter-mute button; preserve the selected route through same-call recovery. |
| VOICE-03 | Put Reconnect audio in call controls only when needed, keep it pending until media is ready or fails, and reject repeated clicks. Recovery keeps the same call and authority. Presenter mode has no received audio playback, so it does not offer Enable audio. |
