# 03 · Seat robustness (REQ-G7, offer lifetime, REQ-G6 live check)

## G7 — an expired offer returns the Agent to available

**Today.** When an offer expires unaccepted, `_terminal_offer`
(`calls/repository.py`) sets the Agent's presence **offline**, while the
browser's last presence came from a heartbeat that reported `reserved`
(REQ-G5) and the heartbeat loop only runs while local state is `available`,
so nothing refreshes it. The seat shows "Call waiting" with a live "Go
available" button (UIM-63). The Agent did nothing wrong and has to re-arm.

**Change.**
- Server: on `expired` and `declined`, restore the presence that was
  reserved to **`available`** when its lease is still live (`lease_expires_at
  > now`); only an expired lease goes offline. The Agent was available a
  moment ago and did not leave. Keep `reserved_call_id` cleared.
- Browser (`hosts/paired/useRoomEntry.ts`): when the offer poll returns no
  offer while local presence is `reserved`, run one heartbeat immediately
  (it now returns the current presence for `available`/`reserved`/`active`
  and 409s for offline → set presence `null`). The label goes back to
  "Waiting for a Caller" without a click.

**Tests.** Repository: offer expiry with a live lease → presence
`available`, `reserved_call_id` None; with a lapsed lease → `offline`.
`test_offer_expires_deterministically_and_clears_reservation` updated to the
new truth. Frontend: offer poll `null` while reserved → one
`heartbeatPresence` call → presence reflects the response.

**Verified when.** Live: caller starts, nobody accepts for 30 s, the Agent
seat shows "Waiting for a Caller" on its own and the next caller start is
acceptable.

## Offer lifetime

**Today.** `offer_lifetime_seconds` defaults to 30 (`calls/models.py`, bounds
5–120) and is not exposed in `LimitsConfig`; in a real two-browser demo an
Agent who is looking at the caller loses the offer.

**Change.** Default **60 s**; expose `offer_lifetime_seconds` under
`[limits]` next to `max_call_seconds` (`config.py`, wired in
`runtime/composition.py`), bounds unchanged. Update tests that pin 30.
The local profile may set 90.

**Verified when.** A caller start survives a 45 s pause before accept.

## G6 — live check

Built and tested; not yet exercised with a genuinely hidden tab. Acceptance
is manual: hide the Caller tab for 5+ minutes mid-call, return, send a
message — it must go through with no "Retry message". Record the result in
the QA log under UIM-61 and flip REQ-G6 to Verified.
