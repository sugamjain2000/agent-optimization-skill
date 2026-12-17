# Companion Replay service

An independent service for deterministic authored-story compilation and immutable
recording delivery. It does not import live gateway services or use provider APIs.

Source provenance: the initial compiler was ported from EXEC commit
`acf576709b757d3f4d63a67b87fa2afef6fde4d3`, `apps/demo-api/src/storyboards/`.
Its canonical model definitions remain owned by Demo Console's Kit.

## Run locally

From the repository root:

```sh
uv sync --project middleware/replay
uv run --project middleware/replay companion-replay \
  --pack demo-build/demo-example/03-build/companion-replay/capture-reference \
  --catalog middleware/replay/recording-shapes/catalog.json \
  --contract-root middleware/gateway/src \
  --check --check-story
uv run --project middleware/replay companion-replay \
  --pack demo-build/demo-example/03-build/companion-replay/capture-reference \
  --catalog middleware/replay/recording-shapes/catalog.json \
  --contract-root middleware/gateway/src \
  --static-dir frontend/dist-replay \
  --host 127.0.0.1 --port 8182
```

Build the dedicated Replay frontend before supplying `--static-dir`. Omit
that argument for API-only service use. The wheel includes projected canonical
DTOs and the real-evidence catalog; an installed wheel needs `--pack` or `--library` and
any optional static directory. No provider settings or credentials are accepted.

## Pack and artifact contract

Select one directory containing `manifest.json`. Its strict manifest declares
`schemaVersion: 1`, `packageId`, `displayName`, `customerCard`,
and a source. Optional host fields are `description`, `disclaimer`, `welcome`, and
`initialPosition` (`-1` or `0`, default `0`). An authored source declares
`kind: "authored"` and `frames: "frames.json"`, with optional `checklist`
and `story`. New customer builds omit `story` and keep the presenter script
in `demo-build/02-spec/presenter.md`. An imported source declares `kind: "recording"` and
`recording`. Every path is confined to the selected pack, including symlinks.

`GET /api/replay/package` returns presentation data, `sourceKind`, a fixed
`recordingUrl`, and `artifactId`. A pack with a saved `replayId` uses its UUID-scoped recording URL; legacy packs keep `/api/replay/recording`.
`GET /api/replay/recording` returns the canonical recording. Both responses
carry `ETag: "<artifactId>"` and `X-Replay-Artifact-Id: <artifactId>`; conditional
requests can return 304. The ID is SHA-256 over exact manifest and source-file
bytes, delivered recording bytes, canonical DTO revision, and catalog/evidence
revision. Compiler changes that alter recording output therefore change the ID.
Cursor movement does not call the service.

The service compiles and validates once before readiness, then retains immutable
bytes for its lifetime. Editing a pack requires a restart. Library requests
address a configured demo directly; there is no mutable process-wide active demo. Imported recording bytes
are preserved, while authored recordings receive deterministic synthetic IDs
and timestamps. `/healthz` and `/readyz` report readiness. Live API routes are
absent from the standalone service.

Imported recordings must match the exact original bytes and SHA-256 of the
catalog's reviewed real source capture. Complete-recording import admission is
separate from reusable authoring-shape admission: the original golden includes
all recorded sequences, while new or modified imports require reviewed
recording admission before startup. Structural validation and safe HTTPS citation
checks still run before this admission check. The service never silently masks
or rewrites imports. Use the authored compiler for custom story content within
the admitted shapes and source contracts; review and admit additional real captures before
importing them.

The optional `--check-story` authoring check checks declared source use for every
authored pack. If `source.story` is present, it also compares that file's
`## Beat N — Title` headings with frame titles. Existing packs retain this
check; a new pack needs no duplicate narrative. The check does not read the
presenter script or grade requirement coverage, claims or narrative quality.
Runtime startup does not open story prose, and prose is not part of the
recording identity. A declared story path remains confined to its pack.

## Authoring version 2

`frames.json` has `schemaVersion: 2`, optional `sources`, and ordered `beats`.
Each beat needs a `title` and a `highlight` naming content emitted and visible in
that beat. Speech stays explicit through `caller` and `agent`; generated
guidance never becomes spoken transcript. Fields and limits are defined by
`src/companion_replay/models.py`; unknown fields fail validation.

| Field | Authored behavior |
| --- | --- |
| `guidance` | `title`, `action`, optional `reply`, `steps`, `when`, `cites`, and `asks: [{question, answer}]`. |
| `sources` | Top-level named `{title, url?, snippet?}` entries. `cites` resolves a declared source; URL is safe HTTPS. |
| `ask`, `answer`, `cites?` | A reactive question and answer, with optional citation. Emits one correlated inquiry → submitted → waiting → answer → completed operation. An ungrounded answer stays ungrounded. An initial safe `readonly-tool` can attach to this answer when the beat has no guidance; its telemetry falls between waiting and answer, with the same execution identity. Reactive `confirmed-tool` attachments are rejected because Replay does not yet reconcile their embedded answer attachment with later gate outcomes; this is a Replay lifecycle limitation, not an unknown provider shape. |
| `checklist` | `{step, state: "active" or "done", collect?: {...}}` against the declared workflow definition. Start with the first step, collect only its declared variables, complete required values before marking done, and advance sequentially. Completed steps retain collected values. |
| `chips` | Nonempty string map emitted as a Kit-owned blackboard merge. Collected workflow variables also emit this merge. |
| `smartReplies` | List of `{text, confidence?}` replacing the previous batch. Omission retains it; `[]` explicitly clears it. Clear beats must highlight other emitted content because an empty reply list has no visible target. This app command does not change how empty live provider responses are normalized. |
| `sentiment` | `{score, label, magnitude?}` with finite score −1..1 and lowercase `positive`, `neutral`, or `negative`. Attributed to the latest explicitly authored caller message. |
| `statuses` | List of `{stage, state, message?}` typed notices; stable Replay codes are generated. These are owned status surfaces, not a claim that Google emitted a notice. |
| `tool` | Existing masked `readonly-tool` and preview-only `confirmed-tool` patterns. A failed state requires `error` ≤500 characters, optional `retryable`, and no result. Confirmed failure follows the pending execution; read-only failure can be the first execution. Arbitrary result keys and business-write success remain rejected. |

The coverage pack at `middleware/replay/tests/fixtures/capability-coverage` demonstrates these
fields in fifteen beats. It is an authored contract demonstration, never a
captured provider conversation. A blackboard-only update needs another emitted
surface to highlight; the current target contract has no blackboard region.

## Evidence boundary

The neutral `demo-build/demo-example/03-build/companion-replay/capture-reference` example exercises seven checkpoints
across the six real-evidence shapes: transcript, basic guidance, initial
workflow, masked read-only tool, confirmed preview tool, and structured summary.
The same catalog separately declares nine `contractShapes` with pinned
`contractSources`: observed module render behavior, bundle-derived field
schemas, and Kit/gateway-owned semantics. Exact source snapshots, Git commit,
SHA-256, selectors, origin, and required evidence classes are validated at
startup; tests verify snapshots equal their original Git bytes. Synthetic
fixtures are not an admitted evidence class. No fake recorded events are used
to satisfy a source-contract admission.

This allows authored guidance sources/questions, reactive dialogue, sequential
workflows, blackboard updates, replies and explicit clearing, sentiment,
typed notices, and bounded failed-tool presentation. It does not establish
that a current Google profile emits each surface, that module-native rendering
exists for every canonical field, or that an arbitrary tool output is safe.
Unknown mappings and tool projections still fail before readiness.

## Verify

```sh
cd middleware/replay
uv run pytest -q
uv run ruff check src tests
uv run mypy src/companion_replay
```

`companion_replay.app.build_router` and `load_replay_library` are also the
composition boundary for the full Console host. That host owns its lifecycle
and configuration; the Replay package never imports it.


## Replay presentation and demo libraries

A manifest can save `replayId` as a UUID and name a pack-local `presentation`
JSON file. The UUID is authored once and retained through rebuild, restart,
rewind and demo selection. Presentation requires this UUID; legacy single-pack
click-throughs can omit both fields. Timing is separate from canonical events.
Changing presentation changes the artifact identity without changing recording
bytes or synthesizing speech from guidance.

Use `--library demo-build/demo-example/03-build/companion-replay/replay-library.json` instead of `--pack` to select an
explicit set. The library file is strict JSON:

```json
{
  "schemaVersion": 1,
  "defaultReplayId": "8f9602ba-2c36-4f7d-bb86-83abc6b5fb9e",
  "packs": ["demo-one", "demo-two"]
}
```

Each path is a directory below the library file's parent; traversal and external
symlinks are rejected. Every pack must have a saved UUID. Duplicate UUIDs,
duplicate package IDs, an unknown default, or any invalid pack prevent readiness.
`--check --check-story` checks every included authored story. In the full Console,
`[replay] library = "replay-library.json"` selects a file under the current build’s `companion-replay/` folder when
Replay is enabled; without a library, `selected` names a story directly under `companion-replay/`.

`GET /api/replay/library` returns `{schemaVersion: 1, defaultReplayId, demos}`.
Each demo contains `replayId`, `packageId`, `displayName`, `packageUrl`, and
`artifactId`. A legacy single-pack library has a null UUID and its normal alias.
`GET /api/replay/demos/{UUID}/package` and `/recording` serve immutable bytes for
that configured demo. The unqualified package/recording aliases always serve the
configured default, including while different browsers select different demos.
Unknown UUIDs return 404. Library and artifact responses support ETag/304.

The authored presentation file contains `schemaVersion: 1`, optional
`eventDelayMs` (default 500), `draftMs` (800), `sendMs` (250), and `beats` overrides:

```json
{
  "schemaVersion": 1,
  "eventDelayMs": 500,
  "draftMs": 800,
  "sendMs": 250,
  "beats": [
    {"beat": 2, "durationMs": 2200, "actions": [
      {"atMs": 600, "kind": "expand", "target": "guidance"},
      {"atMs": 1000, "kind": "scroll", "target": "assist", "position": "bottom"}
    ]}
  ]
}
```

Beat numbers are one-based. Each event reveals after `eventDelayMs`; explicit
human-agent transcript events first stage a draft for `draftMs`, then show a send
phase for `sendMs`, then reveal the canonical message. No other event creates a
composer draft. Default duration is the last cue plus 500 ms; an explicit duration
must contain every cue. Delays range from 1 to 60000 ms, action times and beat
durations from 0 to 600000 ms, with at most 50 actions per beat.

Actions are typed and scripted directly: `tab` targets proactive/reactive/summary;
`expand` targets guidance/workflow/sources/tool; `scroll` targets transcript/assist
and top/bottom; `approve` selects the single eligible pending tool automatically.
An explicit compiled `executionId` disambiguates multiple eligible tools. Targets must exist at the
authored time. A same-time reveal precedes an action. Approval is permitted only
at time zero of the immediately following completion beat, with the matching
execution pending in the previous prefix and RUNNING then COMPLETED in that
beat. It plays an already recorded outcome; it cannot execute a tool. The compiled cue always includes the resolved execution ID. For the uncommon
ambiguous case, read it from the compiled recording; timing edits leave it unchanged. Failed outcomes and reactive confirmed tools are outside this approval
choreography.

The `summary` tab may open before a summary exists. An optional
`create-summary` action clicks **Create summary**, then shows a preparing state
until the canonical summary arrives later in that same beat. The compiler and
player reject a creation cue after the summary or without a later result. This
is host choreography; it does not invoke a model or write to a record.

The package descriptor inlines compiled `presentation: {schemaVersion: 1, beats}`.
Each beat has `checkpointId`, `durationMs`, and ordered `cues`. A cue has `atMs`
and one of: `kind: "reveal", throughSequence`; `kind: "draft", messageId, text`;
`kind: "send", messageId`; or `kind: "action", action` with the typed action above.
Send is a visual phase: canonical transcript commits on the subsequent reveal.
The player validates this contract before playback and executes it locally.

## Authored tool display and progressed openings

`authored-tool` and `authored-confirmed-tool` are explicit **scripted display**
patterns admitted from the pinned Kit field contract. They do not represent
captured Google executions. A pack that carries a `disclaimer` uses it for
this provenance.
The existing `readonly-tool` and `confirmed-tool` patterns retain their captured
masking, key and preview restrictions; imported recordings still require exact
reviewed bytes.

Both authored patterns use the existing `ref`, `name`, `label`, `state`,
`description` and `inputs` fields. Action `name` accepts lowercase letters,
digits, underscores and hyphens (up to 64 characters); local `ref` keeps its
hyphen-only grammar. `inputs` is a bounded display map of up to 50 string values
of at most 500 characters, with keys at most 128 characters. Authors supply
safe display summaries, never raw arguments. Nested objects, credential keys,
full provider resource paths, credential material and JSON object/array strings
are rejected. These checks do not replace reviewing authored content.

Use `resultPreview` for an authored plain-text result of 1–2,000 characters;
`result` remains exclusive to the captured confirmed-tool pattern. For example:

```json
{"ref":"search-1","pattern":"authored-tool","name":"search_flights",
 "label":"Search alternate flights","state":"completed",
 "inputs":{"origin":"AUS","destination":"ORD"},
 "resultPreview":"Two authored flight options meet the arrival deadline."}
```

`authored-tool` admits a single completed or failed display. It does not imply
that a read or business write occurred. `authored-confirmed-tool` begins with
`needs-confirmation`, a description and optional `risk: "low" | "medium" |
"high"`. Its later beat reuses the same reference, name and label, omits inputs,
description and risk, and supplies either a completed `resultPreview` or failed
`error`. Compilation emits RUNNING followed by the terminal outcome. The
existing scripted approval action supports completed outcomes only.

A checklist may begin with its first step `done` when all required variables
are collected. The first snapshot then shows that step DONE and the next step
ACTIVE. Later transitions remain contiguous, and skipped steps or missing
required values fail. This is an authored initial state using the existing
gateway-owned workflow contract.

A beat containing both explicit `agent` speech and `ask` may set
`agentBeforeInquiry: true`. This emits any tool outcome first, then the spoken
reply, then the reactive inquiry/answer. Otherwise the existing event order is
unchanged. The field requires both pieces of authored text and never promotes
a suggested reply into speech. The [Cymbal compatibility pack](tests/fixtures/cymbal-compatibility/README.md)
uses this to show approval before speaking the waiver promise while preserving
the eight visible story beats.

## UIM runtime

`companion_replay/uim_runtime/` serves the Google UI Modules connector contract
with no provider: a replay-local Socket.IO notifier, a token mint, a
Dialogflow-shaped proxy answering from the pack's scripted replies, and a tape
player delivering provider-shaped envelopes under synthetic
`projects/replay/locations/global` names. `ReplayUimRuntime` composes them off a
validated library; the host mounts its token/proxy/control routers and the
notifier ASGI app — see `docs/reference/uim-transport.md` and
`gecx-executive-demo/shell/api/src/main.py` for the reference composition.
