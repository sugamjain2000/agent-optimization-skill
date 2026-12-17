# Caller details: what replaces the parking lot

> Retained behavior note; content review pending. Check the current provider
> contract and implementation before treating an observation as a guarantee.

The Companion edition of `cx-agent-demo-console/library/tools/caller-details.md`.
CX's version is a `note_caller_details` tool plus a `before_model` callback
that rewrites the CXAS agent's own system instruction every turn, so a fact
the caller gave in turn two is still visible to the model in turn nine. A
Companion Agent has no system instruction the console can rewrite mid-call
— `overarchingGuidance` and every guidance card's text are fixed at push
time (`demo-build/03-build/live-companion/README.md`); nothing in this repository's
control injects state back into whatever Google's skill re-reads each turn.

## What actually carries the fact forward

Two things do, and neither is a callback:

- **The transcript itself.** Proactive guidance re-evaluates against the
  live conversation on every `END_USER` turn
  (`docs/requirements/provider-contract.md` REQ-A4), and a reactive query
  answers "with the thread's earlier turns in context"
  (REQ-I4). A caller-stated fact is not lost the way a CX agent's own
  working memory can drift over many turns — it is available to Google's
  skill for as long as the conversation lasts, precisely because we never
  own the loop that would need reminding.
- **Tools that return the whole record in one call.** `member-lookup.md`'s
  `get_member_context` deliberately returns every domain's facts together
  so the human agent never needs a second lookup mid-call for something
  the first one already covered — the tool description says so directly:
  "so you do not need a separate lookup per topic." Designing a tool this
  way is this library's actual mitigation for "don't ask twice," done at
  the tool-design layer instead of a runtime callback.

## What has no equivalent

A fact the caller volunteers that isn't a lookup result and isn't a
workflow step's own captured variable — a callback number, a preferred
time to be reached — has nowhere Companion-native to be written down for
later re-surfacing. `claim-documentation-sop.md`'s `captured_variables` is
the one real persistence mechanism this architecture offers, and it's
scoped to one running SOP's own steps, not general free-form details from
the caller.

*Named requirement:* `docs/requirements/provider-contract.md` REQ-I5 —
"IF the Companion Agent answers a turn by refusing to retain what it was
told, THEN it SHALL deny holding that fact for the remainder of the thread,
irrecoverably" — is evidence this gap is real, not merely a design
symmetry with CX. A package whose brief needs a caller detail carried past
where a tool or a workflow step can hold it is a genuine open question for
the register, not something to paper over with an instruction that has
nowhere to live.
