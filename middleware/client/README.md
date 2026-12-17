# Companion Kit

GECX Demo Console owns `@gecx/companion-kit`. Implement reusable client,
workflow, React, and native Google UI Module changes here. Agent Assist Demo
Console consumes a pinned source export at `middleware/client/`; its gateway,
application, and recording integrations remain in that repository.

The package exports `.`, `./core`, `./react`, `./assistant-ui`, `./uim`, and
the transport-free `./replay` interface. `./assistant-ui/state` binds host state
to chat without importing a live client; hosts can pass a `convertMessage`
option to preserve their own formatting and provenance. Host `send` and `ingestEnvelope` are
the default. Select `transport: 'sse'` or `'websocket'` explicitly for a
Kit-owned stream. Existing recording validation uses
`companion_recording_v1`; extending live workflow types does not silently
extend that strict recording schema.

## Updating to 0.3.0

The nonfunctional Ask speech-input hook and its options are removed. Native
React Ask uses text; conversation audio and microphone ownership stay with
the application. This is the only public API removal in this update.

The client-only chat hook now observes client updates. Tool-result submission
records completion after acknowledgment and cannot restore an old result after
reset/disconnect. Recording-schema admission runs on first validation instead
of ordinary core import; recording exports and strict validation remain.
The UIM join guard stops after exhausted recovery and cancels pending joins
on unsubscribe/dispose. The existing Google asset pin is unchanged.

Replay, Cue, tool calling, host transports, and the interactive design palette
remain supported. The earlier design/review notes in `docs/` retain historical
observations; they do not qualify provider features or current integration
coverage. This source version does not publish an npm package.

## Consumer updates

From a GECX checkout at the desired committed revision:

```bash
uv run --no-project python scripts/distribution/companion_kit.py sync \
  --consumer /path/to/consumer --destination middleware/client
uv run --no-project python scripts/distribution/companion_kit.py check \
  --consumer /path/to/consumer
```

The first adoption of an existing copy requires an intentional `--force` after
reviewing its differences. Later updates use `sync --ref <commit>`; local
managed edits are refused. The consumer's `companion-kit.toml` records the
source URL, exact commit, version, destination, and hashes. Commit the receipt
with the exported source. Source comes from Git, including when this checkout
has uncommitted work.

Consumers fetch the receipt's source commit and run that revision's tool; AA
provides `repo-tooling/distribution/companion-kit.py` for this flow. `check`
compares against the recorded commit and reports changed, missing, and added
managed files. AA's normal gate runs the exported tool's `check-receipt`
locally, without GitHub access; its wrapper's `check --verify-source` fetches
the recorded commit for a full provenance check. The package's generated
`companion-kit.source.json` carries provenance through AA's legacy exports. Dependencies, caches, results, source-owner docs, and
consumer-owned `AGENTS.md` neighbours are outside the managed export.

Hosts that alias the Kit's TypeScript source must resolve React and
`@assistant-ui/react` types from their own installed peers, matching the
bundler's deduplication. Both console `tsconfig.json` files demonstrate this.
The Kit's separate development install is for its portable tests, not a second
assistant-ui type/runtime identity inside the host.

## Verification

`npm run check` and `npm test` check the package. The native browser harness
under `testing/uim/` runs Google's actual modules against controlled local
provider responses; its README records commands and coverage limits. The
source exporter is tested from the repository's Kit check lane.
