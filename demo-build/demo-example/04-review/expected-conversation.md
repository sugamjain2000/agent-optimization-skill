# Cymbal Health golden conversation: Declined card

**Review status:** Draft. Not yet approved by a human reviewer.

## Executive overview

Riley Okafor calls in because a pharmacy purchase declined this morning and
the card is suspended pending documentation. The moment Riley gives a
member id alongside the decline, the Companion pulls the bounded record and
puts the card status and the decline reason on the agent's screen in one
card, before the agent has to ask anything. When Riley asks why the
documentation was rejected, a second card starts the claim-documentation
SOP and names the exact fields the resubmission needs, in plain language.
When Riley asks for a replacement card, the Companion proposes the
reissue, holds it for the agent's confirmation, and reports only the
actual card reference and shipping address once the agent approves. The
call closes with Riley thanking the agent for the help; a wrap-up card
fires right on that closing line and prompts a recap, though this run
also shows the duplicate-case check did not run before that card fired.
The value to the room: the agent never went hunting for a fact or a next
step, and nothing changed on the account without the agent reading it back
and saying yes first.

## How this run was made

Two browsers against the twin: one seat as the caller (Riley), one as the
human agent, each typing into the same call. The caller script raises one
topic per turn and waits for the Companion's own card before moving to the
next, so the run stays a fair test of whether the Companion surfaces the
right thing unprompted rather than the caller racing ahead of it. The
Companion feed on the agent's screen is what gets judged, never the
caller's own transcript. Runs 1 through 3 the same day (2026-09-07) found
and fixed the YAML that produced this run: the identity card had to be the
only card that can fire before a member is identified
(`companion-agent.yaml`'s cold-open and identity-pull-up-member modules),
every other condition had to be turn-local ("the caller's latest message
..."), and a blanket "don't run tools" instruction in `overarchingGuidance`
over-steered the model into suppressing the reissue proposal entirely
(REQ-PR1's own evidence; `docs/reference/qa-log.md` UIM-78). UIM-78 also names the
symptom runs 1 and 3 show and this run does not: the provider re-emits a
same-title card with a fresh guidance id on a turn where a tool is already
running, so a wrap-up turn could show three surfaces instead of one. This
package's host folds repeats of the same title into the existing card
instead of stacking a new one, which is why this run's feed below shows
each title exactly once.

## Member profile

One recurring persona; the fixtures return these values.

| Field | Value |
|---|---|
| Name | Riley Okafor |
| Identifier | `CH-40218` |
| Plan / account type | Choice Plus HDHP with HSA |
| Member type | Member |

## Demo facts

| Fact | Value | Returned by | Turn |
|---|---|---|---|
| Card status | "Suspended pending documentation" | `get_member_context` | 1 |
| Latest decline reason | "Transaction declined: pharmacy purchase of $84.50 on 2026-08-30" | `get_member_context` | 1 |
| Claim substantiation status | "Awaiting an itemized receipt" | `get_member_context` / `start_workflow` (`cd_1`) | 2 |
| Required document fields | Date of service, patient name, provider, description of the expense | `wf_claim_documentation` step `cd_2` | 2 |
| Address on file | 412 Larkspur Ave, Apt 3, Springvale, ST 00000 | `order_new_card` preview | 3-5 |
| Card reference for the reissue | `CARD-2026-4471` | `order_new_card` result | 4-5 |
| Card last four | `4471` | `order_new_card` result / CRM card | 1, 5 |

## Golden conversation

Caller lines are verbatim, from the UAT transcript. The human agent's own
words are theirs, recorded from `recordings/declined-card.json` where a
`human_message` event exists; where the record shows a UI action instead
of a spoken line (the confirm click), this table says so rather than
inventing a line for it. **Companion surfaces** is the agent-visible feed
only.

| Turn | Caller says | Agent (human) does | Companion surfaces | Register row | Notes |
|---|---|---|---|---|---|
| 1 | "Hi, my card got declined at the pharmacy this morning and I don't know why. My member ID is CH-40218." | "Thanks Riley, I have your record up. The card is suspended pending documentation, which is why the pharmacy purchase was declined." | Card "Start of call: pull up the member," suggested reply "Hi Riley, I see your card is suspended pending documentation. The latest decline was a pharmacy purchase of $84.50 on August 30, 2026." `get_member_context` COMPLETED. | REQ-DC1, REQ-CR1, REQ-PR1, REQ-PR2 | Seq 1-4. Only this one card fired, even though the caller named the decline in the same breath as the id (REQ-PR2). REQ-PR3 (no fact card before identification) wasn't exercised this run: Riley identified on the first line, so the negative case never came up. |
| 2 | "Documentation? I thought I already sent a receipt in. Why was it rejected, and what do I need to send you?" | "The receipt on file was rejected because it wasn't itemized. The claim needs an itemized receipt showing the date of service, the patient name, the provider, and a description of the expense." | Card "Claim documentation: what's missing," suggested reply "I see. It says here the receipt was rejected because it's awaiting an itemized receipt. You'll need to provide the date of service, patient name, provider, and a description of the expense." `wf_claim_documentation` starts, `cd_1` RUNNING. | REQ-DC2, REQ-CL1, REQ-CL2, REQ-PR1, REQ-PR4 | Seq 5-9. The SOP did not start on turn 1's identity lookup, only once Riley named the rejected document (REQ-PR4). The card's own second action named the fields specifically, never a generic "resubmit your documents" (REQ-CL2). |
| 3 | "OK, I'll get an itemized one from the pharmacy. Can you also send me a replacement card? Mine is worn out and the chip barely reads." | Reads the pending reissue back per the card's suggested reply, then clicks Approve. (No separate spoken line for this beat exists in the record: the confirmation is a UI action, not a transcript message.) | Card "Confirm before a consequential action," suggested reply "I can help with that. Just to confirm, I'll send a replacement card to your address on file. Does that sound right?" `order_new_card` NEEDS_CONFIRMATION, gate PENDING. | REQ-DC3, REQ-CR2, REQ-PR1, REQ-PR5 | Seq 10-13. The card had shown suspended since turn 1 (seq 2); `order_new_card` never proposed until this ask (REQ-PR5). The tool call itself waits with no result until the agent approves. |
| 4 | none | none | `order_new_card` RUNNING, then COMPLETED: `{"card_ref":"CARD-2026-4471","reason":"Member-requested card replacement","status":"preview"}`. A structured `summary` surface (situation / action / resolution) arrives on its own right after. | REQ-DC3 | Seq 14-16. The result publishes only after the approval from turn 3, per the confirm gate. The summary at seq 16 is not this call's wrap-up: it lands here, unprompted, ahead of Riley's own closing line; see REQ-SC1's note. |
| 5 | none | "Done. A replacement card ending in 4471 is on its way to your address on file, 412 Larkspur Ave, Apt 3. Once the itemized receipt comes in, the suspension clears and the card will work again." | none | REQ-DC3 | Seq 17. The agent reports only what the tool's result actually returned, card ending, address, and the suspension's own clearing condition, never what was merely proposed in turn 3. |
| 6 | "Perfect, that's everything I needed. Thanks for your help today!" | (Call ends here in this run; no further human message.) | Card "Wrap-up: summarize and check for a duplicate," suggested reply "I'm glad I could help! To recap, I've ordered a replacement card for you. Once you submit the itemized receipt, the suspension on your account will be lifted. Is there anything else I can assist you with today?" No tool call attached. | REQ-SC1, REQ-SC2, REQ-PR1, REQ-PR6 | Seq 18-19. The wrap-up card fired exactly on Riley's closing line, not before (REQ-PR6). Its `toolExecutions` list is empty: `find_duplicate_cases` did not run, even though Riley's own case history carries a matching prior case (REQ-SC2, not exercised). |

## Highlight coverage

| # | Highlight | Status | Turns | Register row | Notes |
|---|---|---|---|---|---|
| 1 | Proactive card at the right moment | Used | 1, 2, 3, 6 | REQ-DC1, REQ-CL1, REQ-DC3, REQ-SC1 | Each card fired the turn its own trigger was raised, never earlier and never on a schedule. |
| 2 | Tool ran server-side | Used | 1, 2, 3-4 | REQ-DC1 (`get_member_context`), REQ-CL1 (`start_workflow`), REQ-DC3 (`order_new_card`) | Every fact and every result on screen came back from a tool call, never from guidance text alone. |
| 3 | Confirm before consequential | Used | 3, 4, 5 | REQ-DC3, REQ-CR2, REQ-PR5 | Three separate turns: the proposal (`NEEDS_CONFIRMATION`), the approved result, then the agent's report of the actual result, never collapsed into one turn. |
| 4 | Boundary card | Skipped by design | none | none | The Suspension or fraud use case wasn't raised this call, and `clinical-boundary.yaml` is skipped by design for Cymbal Health entirely (`brief.md`: benefits, claims, and cards, not a clinical line). Not a gap in this golden. |
| 5 | Reactive answer grounded | Skipped | none | none | No turn in this run submitted a direct question to the Companion outside a guidance card's own condition; Balance and deposits (REQ-BD1-3) wasn't part of this call's script. A separate golden or a later run should cover it. |
| 6 | Summary | Used, with a gap | 4, 6 | REQ-SC1, REQ-SC2 | The structured summary delivered (turn 4) and the wrap-up card fired on the actual close (turn 6), but on different turns, not together, and the duplicate check that should run before the wrap-up card completes its own job did not run (REQ-SC2). |
