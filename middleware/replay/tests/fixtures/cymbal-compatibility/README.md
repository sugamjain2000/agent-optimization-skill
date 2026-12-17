# Cymbal Air compatibility rehearsal

This neutral fictional fixture translates EXEC's existing eight-beat story
from `gecx-executive-demo` commit
`b90822badd2a9d1d3c4e75d16fae2fd7d9bfbd57`, specifically
`demo-packages/cymbal-air/agent-assist/{click-thru.json,agent-checklist.json,companion-story.md}`.
It is authored compatibility coverage, not a provider capture or independent
admission evidence. No live reservation, payment or baggage system runs.

All existing speech, guidance, source text, tool names, result sentences,
variables, confidence and risk remain intact. Structural translation adds v2
metadata, explicit sentiment labels, clearing smart-reply batches and a saved
UUID (`7d03c09e-fdce-464e-9090-c8116f90780b`). The original story/checklist files
remain exact copies of their source. This fixture does not join the default
Console library automatically.

The fee-waiver reply moves from beat4 into beat5 after its scripted approval and
recorded completion, before the existing reactive inquiry. `agentBeforeInquiry`
makes that ordering explicit; the sentence is unchanged. Eight visible
checkpoints remain. The original story's manual-typing direction is historical;
the current user decision scripts the interaction. Pacing and final content/UI
acceptance still belong to Bobby's walkthrough.

Run from the Console root:

```sh
uv run --project middleware/replay companion-replay \
  --pack middleware/replay/tests/fixtures/cymbal-compatibility \
  --catalog middleware/replay/recording-shapes/catalog.json \
  --contract-root middleware/gateway/src --check --check-story
```
