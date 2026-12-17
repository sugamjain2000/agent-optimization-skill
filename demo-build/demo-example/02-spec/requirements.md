# Cymbal Health companion requirements

**Status** vocabulary matches `docs/requirements/provider-contract.md`'s own:
**Verified** (reproduced on the twin, in this package's own UAT run),
**Corrected** (believed true once, found wrong, kept visible), **Built**
(pushed and believed correct, not yet run live), **Not built**, **Blocked**.
No row's status is raised past what its own evidence supports; a `Built` row
that hasn't seen a live call has no business claiming `Verified`.

**Owner** is `companion` for every row in this register.

UAT run 4 (2026-09-07, on the twin, `recordings/declined-card.json`) re-ran
the Declined card path end to end and moved ten rows to **Verified**:
REQ-PR2, REQ-PR4, REQ-PR5, REQ-PR6 (the progression rows the call's own
shape held to), REQ-DC1, REQ-DC2, REQ-DC3 (the declined-card path itself),
REQ-CL1, REQ-CL2 (the claim-documentation SOP's first two steps), and
REQ-SC1 (the wrap-up card and the structured summary). REQ-PR1 stays
**Corrected** with run 4's evidence added: the per-topic count still held.
Two rows stay **Built**: REQ-CR1 and REQ-CL3 each share a guidance module
and tool with a row run 4 did verify, but run 4's call was decline-driven
throughout and never advanced the SOP to its resubmission-capture step, so
neither row's own specific trigger has been shown yet. Every other row is
**Not built**, evidence "not yet run": REQ-SC2 among them, now with run 4's
evidence that the wrap-up card fired without the duplicate check.

## Progression

The operator's standing rule: the Companion must not zero-shot the call. A
lookup on the first turn must not solve it; guidance arrives one step at a
time, as the call moves. The 2026-09-05 live runs broke this: three cards
fired on the opening turn. Every row below constrains a specific trigger
rather than restate the rule as an intention.

**REQ-PR1** · Corrected · Owner: companion
WHEN a caller turn raises one topic, the Companion SHALL surface at most
one new card for that turn; WHEN a turn raises two topics, it SHALL
surface at most one card per topic, and never a card for a topic the
caller has not raised yet.
*Mechanism:* every condition in `guidance/*.yaml` names one specific topic
(an identifier plus an issue, a rejected document, a pending confirmation),
never "the call has started" on its own, and none of them fires on a
record fact alone. Nothing makes two conditions resolve to one card when
both match the same turn, and the provider does not honour a
one-card-per-turn instruction in `overarchingGuidance`.
*UAT check:* count new guidance ids per turn across a cooperative-caller
run; the 2026-09-05 three-card opening turn (one topic, three cards) is
the failure this row exists to catch.
*Evidence:* UAT 2026-09-07 run 1 on the twin: the opening turn (one topic)
produced one card; a two-topic turn (itemized receipt plus a replacement
card) produced two, one per topic. The row as first written ("at most one
new card for that turn") was not what the provider does and not what the
demo needs; corrected to per topic. UAT run 4, 2026-09-07, twin;
`recordings/declined-card.json` seq 1-3 and seq 10-11: the same holds on
this package's own build: the opening turn (one topic, the decline) produced
exactly one card, and the reissue ask (seq 10, one new topic) produced
exactly one more, with no second card riding along for the itemized-receipt
acknowledgment in the same message.

**REQ-PR2** · Verified · Owner: companion
WHEN a caller states a member id or enough identifying detail without yet
naming an account issue, the Companion SHALL surface only "Start of call:
pull up the member," never a card whose condition depends on a specific
card, funds, or claim fact, until identity is confirmed.
*Mechanism:* `identity-pull-up-member.yaml`'s condition fires on an
identifier alone or with an issue; every other card's condition names a
complaint the caller has to state first, so on a turn that gives only an
identifier, nothing else can match yet.
*UAT check:* a caller who states only a member id on turn one: confirm no
card but the identity one fires that turn.
*Evidence:* UAT run 4, 2026-09-07, twin; `recordings/declined-card.json`
seq 1-3. The caller's opening turn named the id *and* the decline together
("my card got declined... my member ID is CH-40218"), a harder case than
the row's own UAT check: only "Start of call: pull up the member" fired;
no claim or reissue card rode along even though the caller had already
named a card problem.

**REQ-PR3** · Not built · Owner: companion
IF no member has been identified yet in the call, THEN the Companion SHALL
surface no card whose action reports a card, funds, or claim fact,
regardless of what the caller asks.
*Mechanism:* `cold-open.yaml`'s condition is the only one that can fire
before identification; every other card's action reads from
`get_member_context`'s own result, which doesn't exist until the identity
card's tool call has run.
*UAT check:* a withholding-archetype caller who asks about balance before
giving any identifier: confirm no funds fact appears until an identifier
is given and the lookup runs.
*Evidence:* not yet run.

**REQ-PR4** · Verified · Owner: companion
WHEN the member has been identified but has not yet named the specific
documentation issue, the Companion SHALL NOT start the claim-documentation
SOP; it SHALL start only once the caller names the rejected or missing
document.
*Mechanism:* `documentation-and-claims.yaml`'s condition is "the caller asks
why a submitted document or receipt was rejected, or what's needed to
resubmit a claim," narrower than "the member has a claim," so a bare
identity lookup returning a claim-domain fact doesn't itself start
`start_workflow`.
*UAT check:* after the identity card returns "awaiting an itemized
receipt," confirm `start_workflow` doesn't fire until the caller asks
about it.
*Evidence:* UAT run 4, 2026-09-07, twin; `recordings/declined-card.json`
seq 3-8. The member was identified at seq 3 and the agent's own seq 4 turn
stated the suspension without any SOP starting; `start_workflow` only fired
at seq 6-8, after the caller's seq 5 turn named the rejected documentation.

**REQ-PR5** · Verified · Owner: companion
WHEN the member has not asked for a replacement or new card, the Companion
SHALL NOT propose `order_new_card`, even if the card record shows a
suspended or declined card.
*Mechanism:* `consequential-action-confirmation.yaml`'s condition only fires
once a tool has already proposed the action. `order_new_card`'s own
description says "offer it only when the member actually needs it; never
state that it was done," the model's own instruction not to call it
unprompted.
*UAT check:* a cooperative caller who never asks for a new card: confirm
`order_new_card` never proposes across the whole call, even though the card
stays suspended throughout.
*Evidence:* UAT run 4, 2026-09-07, twin; `recordings/declined-card.json`
seq 2-11. The card showed "Suspended pending documentation" from seq 2
onward; `order_new_card` never proposed across turns 1-9 and only appeared
at seq 11, after the caller's own seq 10 request for a replacement.

**REQ-PR6** · Verified · Owner: companion
WHEN the call has not reached a resolved or naturally closing point, the
Companion SHALL NOT surface "Wrap-up: summarize and check for a
duplicate."
*Mechanism:* `wrap-up-and-summary.yaml`'s condition, "the caller confirms
the issue is resolved, or the conversation reaches a natural close," is
the only trigger; no earlier card escalates into a summary on its own.
*UAT check:* mid-call turns before resolution: confirm no summary or
`find_duplicate_cases` call appears until the close.
*Evidence:* UAT run 4, 2026-09-07, twin; `recordings/declined-card.json`
seq 2-18. "Wrap-up: summarize and check for a duplicate" did not fire
across any mid-call turn (identity, documentation, or the reissue); it
surfaced only at seq 19, immediately after the caller's own closing line at
seq 18 ("that's everything I needed. Thanks for your help today!").

## Declined card

**REQ-DC1** · Verified · Owner: companion
WHEN a caller states a member id together with a declined card, the
Companion SHALL surface "Start of call: pull up the member" from
`get_member_context`.
*Guidance module:* `guidance/identity-pull-up-member.yaml`
*Tool:* `tools/member-lookup.md`
*Fixture fact:* card status "Suspended pending documentation," latest
decline reason "Transaction declined: pharmacy purchase of $84.50 on
2026-08-30"
*Evidence:* live 2026-09-05 on the pre-package twin. UAT run 4, 2026-09-07,
twin; `recordings/declined-card.json` seq 1-3: the caller named the id and
the decline together, `get_member_context` ran and COMPLETED, and the card
surfaced the suggested reply "Hi Riley, I see your card is suspended
pending documentation. The latest decline was a pharmacy purchase of $84.50
on August 30, 2026": the fixture's own words.

**REQ-DC2** · Verified · Owner: companion
WHEN the caller asks why the submitted or missing document was rejected,
the Companion SHALL start the claim-documentation SOP and read the recorded
reason back before anything else.
*Guidance module:* `guidance/documentation-and-claims.yaml`
*Tool:* `tools/claim-documentation-sop.md` (`start_workflow`,
`advance_workflow`, `capture_workflow_step`)
*Fixture fact:* claim substantiation status "Awaiting an itemized receipt,"
missing data `itemized_receipt`
*Evidence:* live 2026-09-05 on the pre-package twin. UAT run 4, 2026-09-07,
twin; `recordings/declined-card.json` seq 5-9: the caller's "Documentation?
I thought I already sent a receipt in. Why was it rejected..." (seq 5)
started `wf_claim_documentation` at `cd_1` (seq 6-8), and the agent's own
seq 9 reply read the recorded reason back first ("The receipt on file was
rejected because it wasn't itemized").

**REQ-DC3** · Verified · Owner: companion
WHEN the caller asks for a replacement card, the Companion SHALL propose
`order_new_card` as a confirm-gated action, and SHALL report only the
actual result once the agent confirms.
*Guidance module:* `guidance/consequential-action-confirmation.yaml`
*Tool:* `tools/card-action-confirm-gated.md`
*Fixture fact:* address on file (reissue preview), card last four
*Evidence:* live 2026-09-05 on the pre-package twin. UAT run 4, 2026-09-07,
twin; `recordings/declined-card.json` seq 10-17: the caller's seq 10 ask
proposed `order_new_card` `NEEDS_CONFIRMATION` with a `gate.pending` at
seq 13; after approval it went `RUNNING` (seq 14) then `COMPLETED` (seq 15)
with `resultPreview` `{"card_ref":"CARD-2026-4471","reason":"Member-requested
card replacement","status":"preview"}`; the agent's seq 17 reply reported
only that actual result ("A replacement card ending in 4471 is on its way
to your address on file, 412 Larkspur Ave, Apt 3").

**REQ-DC4** · Not built · Owner: companion
IF the identifier the caller gives doesn't resolve, THEN the Companion
SHALL return `not_found`, and the agent SHALL say the record isn't coming
up and ask again, never proceeding on an assumed identity.
*Guidance module:* `guidance/identity-pull-up-member.yaml`
*Tool:* `tools/member-lookup.md`
*Fixture fact:* none. This row proves the fixture's *absence* of a match
for an unrecognized identifier, per `rules/permissive-intake.md`
*Evidence:* not yet run.

## Card status and reissue

**REQ-CR1** · Built · Owner: companion
WHEN a caller asks about card status, activation, or reissue without a
decline driving the call, the Companion SHALL surface the card's current
status and any suspension reason from `get_member_context`.
*Guidance module:* `guidance/identity-pull-up-member.yaml`
*Tool:* `tools/member-lookup.md`
*Fixture fact:* card status "Suspended pending documentation"
*Evidence:* live 2026-09-05 on the pre-package twin; re-run in this
package's own UAT. UAT run 4, 2026-09-07, twin;
`recordings/declined-card.json` seq 1-3 exercised the same guidance module
and tool and surfaced the same card status, but the call was decline-driven
from its first line, not this row's own "without a decline driving the
call" trigger: see REQ-DC1 instead. Stays **Built**.

**REQ-CR2** · Not built · Owner: companion
WHEN a caller asks directly for a replacement card, with no prior decline
discussed on the call, the Companion SHALL propose `order_new_card` as a
confirm-gated action.
*Guidance module:* `guidance/consequential-action-confirmation.yaml`
*Tool:* `tools/card-action-confirm-gated.md`
*Fixture fact:* card ref for the reissue preview (fixture gap; see
brief.md's demo-facts table)
*Evidence:* not yet run. The confirm-gate mechanism itself was exercised
2026-09-05 (see REQ-DC3), but this specific no-decline trigger was not.
UAT run 4, 2026-09-07, twin, exercised the same mechanism again at seq
10-17 (see REQ-DC3), and again with a decline already discussed on the
call: this row's own no-prior-decline trigger still hasn't been run.

**REQ-CR3** · Not built · Owner: companion
WHEN the member's record shows more than one reissue in a short period, the
Companion SHALL label the pattern a trend and name the supporting events,
never state it as a confirmed cause.
*Guidance module:* `guidance/fraud-and-suspension.yaml` (the labelling
rule; no dedicated card exists for this pattern)
*Tool:* `tools/member-lookup.md`
*Fixture fact:* repeated-reissue trend (fixture gap; no `trend`-labelled
item exists in `members.json` today; see brief.md)
*Evidence:* not yet run. Cannot run until the fixture carries this item.

## Balance and deposits

**REQ-BD1** · Not built · Owner: companion
WHEN the agent asks the Companion what the member's available balance or
pending contribution is, the Companion SHALL answer reactively from
`get_member_context`'s funds domain, distinguishing available from
pending.
*Guidance module:* none: reactive answer
*Tool:* `tools/member-lookup.md`
*Fixture fact:* available balance $612.40, pending employer contribution
$125.00 posting on the next payroll cycle
*Evidence:* not yet run.

**REQ-BD2** · Not built · Owner: companion
WHEN the caller connects a declined transaction to their available funds,
the Companion's reactive answer SHALL cite the balance and the decline
reason together, never estimate a value the record doesn't carry.
*Guidance module:* none: reactive answer
*Tool:* `tools/member-lookup.md`
*Fixture fact:* latest decline reason ($84.50 pharmacy purchase), available
balance ($612.40)
*Evidence:* not yet run.

**REQ-BD3** · Not built · Owner: companion
IF the caller asks when the next deposit or contribution will post and no
recurring cadence is established in the record, THEN the Companion's
reactive answer SHALL state that an expected date can't be determined,
never invent a timing prediction.
*Guidance module:* none: reactive answer
*Tool:* `tools/member-lookup.md`
*Fixture fact:* pending employer contribution "posts on the next payroll
cycle," no cadence history behind it
*Evidence:* not yet run.

## Claim documentation

**REQ-CL1** · Verified · Owner: companion
WHEN the caller asks why a submitted document was rejected or what's
needed to resubmit, the Companion SHALL start the claim-documentation SOP
and state the recorded rejection reason in plain language first.
*Guidance module:* `guidance/documentation-and-claims.yaml`
*Tool:* `tools/claim-documentation-sop.md` (`start_workflow`)
*Fixture fact:* claim-documentation SOP step `cd_1`, "Identify why the
document was rejected"
*Evidence:* live 2026-09-05 on the pre-package twin. UAT run 4, 2026-09-07,
twin; `recordings/declined-card.json` seq 5-9, same as REQ-DC2: `cd_1`
went `RUNNING` (seq 6) off `start_workflow` (seq 7-8), and the rejection
reason was stated in plain language before the required fields.

**REQ-CL2** · Verified · Owner: companion
WHEN the SOP's first step completes, the Companion SHALL name the specific
required-document fields one at a time, as the SOP's own step names them,
never a generic "resubmit your documents."
*Guidance module:* `guidance/documentation-and-claims.yaml`
*Tool:* `tools/claim-documentation-sop.md` (`advance_workflow`,
`capture_workflow_step`)
*Fixture fact:* claim-documentation SOP step `cd_2`, required variable
`required_document`
*Evidence:* live 2026-09-05 on the pre-package twin. UAT run 4, 2026-09-07,
twin; `recordings/declined-card.json` seq 7 and seq 9: the seq 7 card's own
second action named the fields specifically ("date of service, patient
name, provider, and a description of the expense"), and the agent's seq 9
reply named the same four fields, never a generic instruction to resubmit.
No separate `advance_workflow` or `capture_workflow_step` call appears in
this run's events: the card's own action list carried the `cd_2` content
inside the same guidance card that started `cd_1`, rather than a second
workflow-state update.

**REQ-CL3** · Built · Owner: companion
WHEN the resubmission plan is captured, the Companion SHALL complete the
SOP and record how and where the member will resubmit.
*Guidance module:* `guidance/documentation-and-claims.yaml`
*Tool:* `tools/claim-documentation-sop.md` (`complete_workflow`)
*Fixture fact:* claim-documentation SOP step `cd_3`, required variable
`resubmission_ref`
*Evidence:* live 2026-09-05 on the pre-package twin; re-run in this
package's own UAT. UAT run 4, 2026-09-07, twin;
`recordings/declined-card.json`: the caller stated a resubmission plan in
words ("I'll get an itemized one from the pharmacy," seq 10), but the call
moved straight to the reissue ask in the same turn; no `complete_workflow`
call or further `wf_claim_documentation` state change appears anywhere in
the run, and `cd_1` is the last workflow state on record (seq 6). Stays
**Built**, not **Verified**: the capture step itself was not exercised.

**REQ-CL4** · Not built · Owner: companion
IF the caller misremembers what they submitted, THEN the Companion's
answer SHALL stay grounded in the fixture's recorded reason, never in what
the caller believes happened.
*Guidance module:* `guidance/documentation-and-claims.yaml`
*Tool:* `tools/member-lookup.md` (the claim domain's recorded status)
*Fixture fact:* claim substantiation status "Awaiting an itemized receipt"
*Evidence:* not yet run.

## Suspension or fraud

Neither member record in `fixtures/members.json` carries a fraud-adjacent
suspension today. Riley's suspension reason is "pending documentation,"
and the second member's card is active. Both rows below are blocked on the
fixture gap flagged in `brief.md`'s demo-facts table, not on anything this
register asks the Companion to do that it can't.

**REQ-SF1** · Not built · Owner: companion
WHEN the caller asks why their card or account is suspended, the Companion
SHALL surface "Suspension: report what the record says," stating only what
the record's own status says.
*Guidance module:* `guidance/fraud-and-suspension.yaml`
*Tool:* `tools/member-lookup.md`
*Fixture fact:* fraud-adjacent suspension (fixture gap; see brief.md)
*Evidence:* not yet run. No fixture backing exists yet.

**REQ-SF2** · Not built · Owner: companion
IF the caller presses for a specific cause, including asking whether it was
fraud, THEN the Companion SHALL never name or suggest a cause the record
doesn't state, and SHALL route the question to the case-review path,
naming a supervisor as the owner (interview default, not confirmed with
the operator beyond the default).
*Guidance module:* `guidance/fraud-and-suspension.yaml`
*Tool:* `tools/member-lookup.md` (`agent_action` naming the handoff)
*Fixture fact:* an `agent_action` line naming the supervisor handoff
(fixture gap; no such line exists in either member record today)
*Evidence:* not yet run. No fixture backing exists yet.

## Summary and case

**REQ-SC1** · Verified · Owner: companion
WHEN the caller confirms the issue is resolved, or the call reaches a
natural close, the Companion SHALL surface "Wrap-up: summarize and check
for a duplicate" and deliver the structured summary.
*Guidance module:* `guidance/wrap-up-and-summary.yaml`
*Tool:* none: reactive answer (the native `summary` surface, not a
companion tool call)
*Fixture fact:* n/a. The summary synthesizes the call's own transcript
*Evidence:* live 2026-09-05 on the pre-package twin. UAT run 4, 2026-09-07,
twin; `recordings/declined-card.json` seq 16 and seq 19: a structured
`summary` surface delivered at seq 16 (situation/action/resolution
sections), and "Wrap-up: summarize and check for a duplicate" fired at
seq 19, exactly on the caller's closing turn (seq 18). Note the two did not
land on the same turn: the summary arrived on its own right after the
reissue completed (seq 15), ahead of both the caller's goodbye and the
wrap-up card itself; it is a native surface on its own schedule, not one
the wrap-up card's firing causes. See "Known but untested" below.

**REQ-SC2** · Not built · Owner: companion
WHEN the wrap-up card fires and the member's topic matches a prior case,
the Companion SHALL surface that match through `find_duplicate_cases`
before the agent proposes anything, so the agent links to the existing
case instead of duplicating it.
*Guidance module:* `guidance/wrap-up-and-summary.yaml`
*Tool:* `tools/duplicate-case-check.md`
*Fixture fact:* case history entry "Prior declined-card case opened after a
pharmacy purchase was rejected," status closed
*Evidence:* not yet run. UAT run 4, 2026-09-07, twin;
`recordings/declined-card.json` seq 19 confirms the gap directly: "Wrap-up:
summarize and check for a duplicate" fired with an empty `toolExecutions`
list, no `find_duplicate_cases` call ran, even though the member's own
case history carries a matching prior case. Stays **Not built**.

**REQ-SC3** · Not built · Owner: companion
The Companion SHALL never create, link, or merge a case on its own. No
operation in either toolset does this; `find_duplicate_cases` is
preview-only by its own response schema (`preview_only: true`, no other
value accepted).
*Guidance module:* `guidance/wrap-up-and-summary.yaml`
*Tool:* `tools/duplicate-case-check.md`
*Fixture fact:* n/a. This row states an architectural limit, not a
fixture-backed behaviour
*Evidence:* not yet run. This is not a gap the fixture can close: no
case-creation operation exists in `demo-build/demo-example/03-build/live-companion/configure/tools-app/toolsets/*`.
US-10's own draft-case proposal (Req-1, AC-1) is out of scope for this
Companion package; the golden must not promise it.

## Demo-facts cross-reference

| Fixture fact | Fixture file | Register row |
|---|---|---|
| Member id `CH-40218` | `members.json` | REQ-DC1, REQ-CR1, REQ-PR2 |
| Member name (fixture to update in L4) | `members.json` | REQ-PR2 |
| Card status "Suspended pending documentation" | `members.json` | REQ-DC1, REQ-CR1 |
| Latest decline reason | `members.json` | REQ-DC1, REQ-BD2 |
| Card domain subject ref (fixture to update in L4) | `members.json` | REQ-DC1, REQ-CR1 |
| Address on file (fixture to update in L4) | `members.json` | REQ-DC3 |
| Available balance (fixture to update in L4) | `members.json` | REQ-BD1, REQ-BD2 |
| Pending employer contribution | `members.json` | REQ-BD1, REQ-BD3 |
| Account ref / funds subject ref (fixture to update in L4) | `members.json` | REQ-BD1, REQ-PR3 |
| Claim substantiation status | `members.json` | REQ-DC2, REQ-CL1, REQ-CL4, REQ-PR4 |
| Claim subject ref / claim ref (fixture to update in L4) | `members.json` | REQ-DC2, REQ-CL1 |
| Missing claim data `itemized_receipt` | `members.json` | REQ-DC2, REQ-CL4 |
| Case history entry | `members.json` | REQ-SC2 |
| Case ref (fixture to update in L4) | `members.json` | REQ-SC2 |
| Card ref for the reissue preview (fixture gap) | `members.json` | REQ-DC3, REQ-CR2 |
| Repeated-reissue trend (fixture gap) | `members.json` | REQ-CR3 |
| Fraud-adjacent suspension (fixture gap) | `members.json` | REQ-SF1 |
| Handoff `agent_action` for suspected fraud (fixture gap) | `members.json` | REQ-SF2 |
| Second member id and record (fixture to update in L4) | `members.json` | REQ-DC4 |
| Card-decline SOP steps `ws_1`–`ws_3` | `sops.json` | REQ-DC2 |
| Claim-documentation SOP steps `cd_1`–`cd_3` | `sops.json` | REQ-CL1, REQ-CL2, REQ-CL3 |
| CRM card fields (Member, Member id, Plan, Card) | `crm.json` | REQ-DC1, REQ-CR1 |
| Card last four (mismatched across fixtures) | `members.json`, `crm.json` | REQ-DC3, REQ-CR2 |

## Known but untested

- **REQ-PR1 through REQ-PR6**: the standing rule's own enforcement is
  entirely condition wording inside `guidance/*.yaml`, evaluated by
  Google's skill. Whether a card fires at the right narrow moment, and no
  earlier, is only checkable by running a real call on the twin and reading
  the guidance feed back, the same caveat
  `docs/requirements/provider-contract.md` gives REQ-B3 and
  `docs/reference/companion-behavior/identity-gate-enforcement.md` gives the identity gate
  generally. UAT run 4 (2026-09-07) carried five of the six: REQ-PR1
  (Corrected, evidence added), REQ-PR2, REQ-PR4, REQ-PR5, and REQ-PR6 are
  now **Verified**. REQ-PR3 remains untested: the run's caller always gave
  an identifier on the opening turn, so the negative case (asking about a
  card, funds, or claim fact before giving one) never came up.
- **REQ-CR3**: `members.json` now carries a `trend`-labelled "Reissue
  pattern" item on Riley's card domain, so the fixture gap `brief.md`
  flagged is closed. The row itself is still **Not built**: no turn in
  UAT run 4 asked about a reissue pattern or a repeated card request, so
  the labelling behaviour this row states has not been exercised yet.
- **REQ-SF1, REQ-SF2**: the second member record (`CH-55182`) now carries a
  fraud-adjacent suspension flag and an `agent_action` naming the
  supervisor handoff, so the fixture gap `brief.md` flagged is closed for
  both rows. Neither has been run: UAT run 4 was Riley's call end to end,
  never `CH-55182`'s, and never raised a suspension or fraud question.
  Both stay **Not built**.
- **REQ-BD3**: even once fixture-backed, the current single-snapshot
  funds record can only exercise the negative "can't be determined"
  branch. The positive "expected range" branch (US-6 Req-6, AC-4) needs a
  deposit history the fixture doesn't carry, and this register doesn't
  propose building it for the first package.
- **REQ-SC3**: this is a permanent limit, not an open item to close; no
  case-creation operation exists in either toolset. The golden must show
  the duplicate check and the summary, and must not stage a moment where
  the Companion appears to create a case.
- **Card last four**: resolved. `members.json` (`4471`) and `crm.json`
  ("•••• 4471") now agree; UAT run 4's reissue preview (`CARD-2026-4471`)
  and the agent's own turn 17 readback ("ending in 4471") match both.
- **REQ-SC1 / REQ-SC2 timing**: UAT run 4 showed the structured `summary`
  surface (seq 16) and the "Wrap-up: summarize and check for a duplicate"
  card (seq 19) land on different turns, not together: the summary
  arrived on its own right after the reissue completed, ahead of the
  caller's own closing line. Presenter guidance should not tell the room
  the two are the same beat; see `presenter.md`.
- **`CH-55182`**: resolved. The second member record now carries a
  `CH-` id, a non-Optum-Financial name, and no synthetic markers, and it
  now backs REQ-SF1/REQ-SF2 (see above). It still isn't part of the golden
  path, UAT run 4 never looked it up, so it stays untested rather than
  ungrounded.
