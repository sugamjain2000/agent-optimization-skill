# Multi-intent: what replaces the open-items list

> Retained behavior note; content review pending. Check the current provider
> contract and implementation before treating an observation as a guarantee.

The Companion edition of `cx-agent-demo-console/library/tools/multi-intent-todo.md`.
CX's version is an `update_todo` tool plus a callback that re-surfaces the
open list in the agent's own instruction every turn, because a CXAS agent
can lose track of a second intent five turns after it was raised.

Nothing in this architecture tracks an open-items list, because nothing in
this architecture has a running instruction to re-surface it into. Two
things take its place, both weaker than a tracked list and both worth
naming honestly in the register rather than assumed away:

- **The transcript is the only record.** A guidance card's condition can
  reference "a second, unresolved request earlier in this call" in
  principle, but whether Google's skill actually reconciles that against
  the live transcript on a given call is not something this repository
  controls or can unit test — it's the same category of uncertainty
  `identity-gate-enforcement.md` describes for the identity gate, applied
  to a harder case (two things, not one).
- **The wrap-up card's recap action is the backstop, not a fix.**
  `wrap-up-and-summary.yaml`'s first action tells the human agent to recap
  what was done before closing — a human noticing "I never got back to the
  second thing" at that point is a person catching what no card enforced
  earlier, which is exactly the failure mode CX's callback was built to
  prevent in code.

## What this means for the register and golden

- A use case with two intents in one caller line is a real register row,
  scored the same way CX scores it: not by which tool ran, but by whether
  the second intent got handled at all by the time the call closed
  (`simulations.md`'s rule 5, carried over unchanged: judge behaviour, not
  the tool name).
- The golden's Highlight coverage table
  (`templates/highlights.md`) marking "Multi-intent in one utterance" Used
  is a stronger claim here than in a CX golden, because nothing in the
  build enforced it — it is UAT evidence, not a designed guarantee, and the
  golden should say so if the coverage came from one clean run rather than
  a repeated one.
