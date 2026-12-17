# Demo review

Before implementation, complete [script-review.md](script-review.md) using the
[adversarial review procedure](../02-spec/README.md#adversarial-script-review-before-building).
The experience rehearsal below happens after implementation.

Rehearse the actual [presenter script](../02-spec/presenter.md) against the
[requirements](../02-spec/requirements.md) and supported behavior in the
[design](../02-spec/design.md). Identify the candidate commit (and any uncommitted
changes), selected mode, renderer, viewport and requirements reviewed.
Keep observations and results here; revise the script in `02-spec/`.

## Walk the customer experience

Follow the customer's conversation in order in the intended cockpit. For each
relevant requirement, check:

- Can the agent tell where to look? Does assistance arrive when useful, without
  unnecessary replacement or competing cards?
- Does the knowledge answer address the question, and does its source open with
  a useful supporting excerpt?
- Does process guidance help the agent explain prerequisites and next steps?
  If a workflow is used, do its active step and progression match the conversation?
- Does the agent ask Companion before using the reactive answer? Is the answer
  grounded in the available context and sources?
- Do lookups and actions show the correct purpose and result? Does a consequential
  change follow its required agreement and authorization?
- Does the summary follow its supported trigger and accurately reflect completed
  actions and follow-up without implying an unperformed save?

Use only checks relevant to the agreed requirements. Record the observed result,
requirement refs, issues and anything not exercised; revise and rehearse affected
moments before marking the candidate reviewed.

## Check the selected mode

For **live Companion**, use [live-conversation.md](live-conversation.md) to record
actual responses and visible behavior. Check the configured knowledge and tools
against what the system returned; an expected script or a configuration readback
does not prove the live interaction. The [headless runner](live-companion.md)
checks event delivery; it does not replace cockpit or assistance-quality review.

For **Companion Replay**, use [replay.md](replay.md). Walk every manual advancement,
then Play/Pause, Back and Restart. Confirm that rewinding removes future results
and reset returns to the intended opening. Test renderer and demo switching when
those controls are offered. A passing example suite does not accept customer content.

When both modes or renderers are offered, rehearse each and record differences.
Once the candidate is reviewed, follow [05-deploy/](../05-deploy/README.md).
