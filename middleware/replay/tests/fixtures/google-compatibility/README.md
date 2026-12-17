# Google Reference compatibility rehearsal

Exact content translation of EXEC's `demo-packages/google-reference/agent-assist/`
frames and story at commit `b90822badd2a9d1d3c4e75d16fae2fd7d9bfbd57`.
All source text and both beats remain intact. Added structure is v2 schema,
guidance titles from beat titles, explicit sentiment labels and empty reply
batches matching the previous emitter's clearing behavior. The original story
is copied byte for byte; its reference to translation in Cymbal is historical
prose, not an authored capability in either pack.

Saved UUID: `72eb45d8-ec62-448f-8822-c44d380b9b34`. Playback has two checkpoints,
no explicit agent speech, no tool calls and no fabricated terminal summary.
Suggested replies remain assistance and never become transcript automatically.
This standalone fixture is not included in the default Console library.

```sh
uv run --project middleware/replay companion-replay \
  --pack middleware/replay/tests/fixtures/google-compatibility \
  --catalog middleware/replay/recording-shapes/catalog.json \
  --contract-root middleware/gateway/src --check --check-story
```
