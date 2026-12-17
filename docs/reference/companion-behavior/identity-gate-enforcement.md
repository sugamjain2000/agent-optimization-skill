# Identity gate enforcement: what replaces the state flag

> Retained behavior note; content review pending. Check the current provider
> contract and implementation before treating an observation as a guarantee.

The Companion edition of `cx-agent-demo-console/library/tools/identity-gate-enforcement.md`.
CX's version sets `state["verified"]` from a tool and injects a reminder
into the agent's own instruction until that flag flips — deliberately
light, "give a name and a date of birth and you pass," enforced by code the
build owns.

A Companion Agent has no state flag and no injected reminder. The gate is
entirely the `identity-pull-up-member` guidance card's own `condition`
string (`demo-build/demo-example/reusable-assets/cymbal-health/guidance/identity-pull-up-member.yaml`), evaluated inside
Google's skill against the live transcript
(`docs/requirements/provider-contract.md` REQ-B1: the card fires "WHEN a
caller states a member id together with an account, card, funds, or claim
issue"). There is no second layer behind it that fires if the card
happens not to trigger on a given call.

## What this costs, plainly

CX's callback makes "did the gate happen" a testable fact: a fresh session
carries the reminder, a session after `lookup_by_identifier` doesn't, and a
unit test proves both. There is no equivalent unit test here. Whether the
card fires at the right moment is a property of Google's own condition
evaluation, checkable only by running a real call on the twin and reading
the guidance feed back — exactly the caveat
`docs/requirements/provider-contract.md` attaches to its own REQ-B3
("Verified · probe (weak — see Known but untested)": "no dated live-run
transcript exists for this exact title beyond" one table entry).

## What this means for the register and UAT

- Write the card's `condition` to name the trigger precisely — "a member id
  or enough identifying detail, together with an account, card, funds, or
  claim issue" — not a vaguer paraphrase that might undertrigger or
  overtrigger.
- Treat "the identity card fired before any account detail was discussed"
  as a register row with its own Status, evidenced the same way
  `provider-contract.md` grades its own rows: `probe` (a dated live run) or
  `harness` (a script), never `unmeasured`.
- `simulations.md`'s standing callers include one who opens with the whole
  problem in one breath before giving any identifier — the CX
  library's own live-stream test case for this pattern — because that is
  the shape of call most likely to show the card firing late or not at
  all.
