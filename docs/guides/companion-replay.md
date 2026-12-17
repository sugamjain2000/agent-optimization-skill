# Companion Replay

Demo Console provides a dedicated Replay workspace at `/replay.html`. It plays
an immutable canonical recording with React or Google's actual UI modules.
Timed playback, Back, Next, Restart and eligible recorded approvals run locally
in the browser. Playback controls sit below the call buttons in the left panel.
Next plays one beat and pauses; Play continues across beats. The options menu
contains demo selection, the saved UUID, Assist view selection (when enabled), Restart and the step-through view. Replay never creates a live conversation or executes a tool.

Choose the default Custom UI or Google UI modules panel, and whether viewers may
switch, in `demo-build/03-build/front-end/demo.toml` under `[assist_view]`.
See [front-end settings](demo-build.md#choose-the-assist-view) for both frontend
builds; standalone Replay reads the bundled setting without the live API.

The full Companion runtime remains a separate entrypoint. The console offers
Replay from its workspace; an active call must finish and release its media
resources before switching that workspace. A separate Replay tab leaves the
existing live workspace mounted.

## Run Replay by itself

From the repository root, with the pinned Node version and `uv` installed:

```sh
make sync
make replay-build
make replay-library-dev
```

Open `http://127.0.0.1:8182/replay.html`. The worked example library contains
**Benefits consultation change**, **Card replacement** and **Delivery questions**,
all starting paused. Select it with `BUILD_DIR=demo-build/demo-example/03-build`
on the build and service commands. Use Replay options to select another demo. Switching cancels the previous draft and actions,
loads the new opening, and retains the chosen renderer. UUIDs are saved in each
manifest; the content hash changes independently when a story is edited.

`make replay-dev REPLAY_PACK=demo-build/03-build/companion-replay/my-story` still serves a single pack.
Use `make replay-library-dev REPLAY_LIBRARY=demo-build/03-build/companion-replay/replay-library.json` for a
configured set. Every included story is validated before readiness; restart the
service after pack edits.

For frontend development, `make dev-frontend` proxies `/api/replay` to the
separate loopback Replay service on port 8182. Other `/api` requests continue
to the full console backend on port 8181.

## Create a new click-through story

First establish the customer and standing requirements, map supported behavior
in the design, and review the presenter script. Follow the
[customer build procedure](../../demo-build/README.md) and
[Replay build guide](../../demo-build/03-build/companion-replay/README.md).

Edit the neutral `demo-build/03-build/companion-replay/replay-01/`
scaffold. For another demo, copy that scaffold to a new story directory and save
a new UUID. The [coverage pack](../../middleware/replay/tests/fixtures/capability-coverage)
is a contract test reference; use only patterns the customer requirements need.

`02-spec/presenter.md` is the human-readable script. Implement its speech and
assistance in `frames.json`, and its timing and semantic interactions in
`playback.json`. The presenter script is reviewed by a person; the compiler
reads the authored build data.

The [version 2 field reference](../../middleware/replay/README.md#authoring-version-2)
and [typed models](../../middleware/replay/src/companion_replay/models.py) own the
schema. Validate and rehearse from the repository root:

```sh
make replay-validate
make replay-build
make replay-library-dev
```

Open `http://127.0.0.1:8182/replay.html` and walk the presenter script in the
chosen renderer. Use [the Replay review checklist](../../demo-build/04-review/replay.md)
for experience, source, workflow, action and playback checks. Compiler success
does not establish requirement coverage or narrative accuracy.

`make replay` builds and serves the library; restart it after edits.

Record the reviewed pack revision, artifact ID and browser proof before calling
that story accepted. A new story using existing admitted capabilities needs
pack edits; changing the shared schema or admitting a new tool projection is
upstream work.

## Author a timed replay

Start with the reviewed presenter script and the editable customer replay folder
using the procedure above. Add timing after its frames are correct:

1. Generate a UUID once with `uuidgen`, lowercase it, and save it as manifest
   `replayId`. Give a copied/new demo a new `packageId` and UUID. Keep both stable
   through ordinary edits and rebuilds. Set `presentation: "playback.json"`.
2. Edit the pack's `playback.json`. Timing is local milliseconds. Each beat
   reveals its canonical events in order; explicit agent speech automatically
   receives draft, Send and transcript phases. Guidance alone never becomes speech.
3. Add only the needed semantic actions. No click recording or editor is involved:

   ```json
   {
     "schemaVersion": 1,
     "eventDelayMs": 400,
     "draftMs": 900,
     "sendMs": 250,
     "beats": [
       {"beat": 2, "actions": [
         {"atMs": 1600, "kind": "expand", "target": "guidance"}
       ]}
     ]
   }
   ```

   Supported actions are tab selection (`proactive`, `reactive`, `summary`),
   expansion (`guidance`, `workflow`, `sources`, `tool`), scroll (`transcript` or
   `assist`, to `top` or `bottom`), and eligible recorded `approve`. Approval is
   authored at zero milliseconds of the completion beat; omit `executionId` only
   when exactly one preceding pending execution has the next recorded
   RUNNING-to-COMPLETED transition. Compilation rejects unavailable targets.
   In Google mode, `expand workflow` selects the native workflow view and
   `expand tool` selects Tool history. `expand guidance`, `expand sources`, any
   tab cue, and `approve` return to the assistant content; approval exposes the
   matching recorded Run control before using it. Previously opened host details
   remain open. Seek and rewind reconstruct both the active view and host details
   from the selected action prefix, so stories need no extra reset cue.
   The [service presentation contract](../../middleware/replay/README.md) owns all
   limits and the compiled cue schema.
4. Add the directory to a library file beside the packs:

   ```json
   {"schemaVersion": 1, "defaultReplayId": "cb5a4a73-c8f9-41e2-991b-e7a840c3b545",
    "packs": ["replay-card-request", "replay-delivery-question"]}
   ```

   Replace these entries with your included demo directories and default UUID.
   Paths stay beneath the library directory; duplicate IDs and invalid packs fail
   startup. Selection belongs to each browser, with immutable UUID-scoped GETs.
5. Validate the whole library and rehearse both renderers:

   ```sh
   uv run --project middleware/replay companion-replay \
     --library demo-build/demo-example/03-build/companion-replay/replay-library.json --check --check-story
   make replay BUILD_DIR=demo-build/demo-example/03-build
   ```

Pause freezes elapsed playback time. Manual inspection and backgrounding pause
until explicit resume. Left/Right navigate beats; Space toggles playback when
focus is outside another interactive control. Drafts appear as complete text,
so reduced-motion mode preserves timing and ordering without typing animation.
Google mode uses actual CDN modules and labeled host details for fields those
modules do not draw. A failed action pauses with an error; it never sends a live
command. Manual clicks inspect or pause the presentation; the authored track
owns the recorded approval sequence. Step-through mode retains manual eligible
approval advancement. Review pacing, claims, small-screen layout and every action
after edits.

## Use Replay inside the full console

The repository's `console.config.toml` enables this explicit composition:

```toml
[replay]
enabled = true
library = "replay-library.json"
```

The configured Replay library lives in the current build’s `companion-replay/` folder.
The full application compiles it at startup and mounts the shared Replay
router at `/api/replay`. In a same-origin production host, the frontend's
`replay.html` uses those endpoints. Existing configurations without `[replay]`
keep that composition disabled. An invalid enabled Replay pack fails startup
before the live provider is constructed.

## Package and runtime boundary

| Component | Source and responsibility |
|---|---|
| Shared canonical contract | Kit-owned Python DTOs and TypeScript canonical reducer/validation. |
| Replay service | `middleware/replay`: strict authoring, recorded-shape admission, validation, immutable delivery and optional static hosting. |
| Replay player | `frontend/src/hosts/replay`: explicit Replay loading and presentation using the shared injected recording player. |
| Full console composition | The [application factory](../../middleware/gateway/src/companion_gateway/main.py) selects the Replay pack and mounts its router. Replay does not import the full console. |
| Replay distribution | A standalone Python wheel and dedicated `frontend/dist-replay` output; narrow source projections are also available through the vendor tool. |

The service wheel includes generated projections of the exact canonical DTO
files and admitted catalog. Canonical definitions remain in one source tree.
`repo-tooling/distribution/vendor.py` projects the service with the same files into a self-contained
source package; the consumer does not prune or patch a full gateway installation.
Existing full middleware consumers receive the Replay dependency beside their
gateway when syncing a revision that includes it. Narrow consumers select
`replay,replay-hosts,library`. EXEC adoption is a later phase.

An installed wheel accepts `--pack` or `--library` and, optionally, `--static-dir`; it does not
need the full gateway, provider settings or a sibling checkout. See the
[service contract](../../middleware/replay/README.md) for manifest fields, API
responses, artifact identity and authoring validation.

## Verification and capability limits

`make check LANES=replay` runs the Replay service's lint, type checks and tests;
`make check LANES=distribution` runs the consumer export tool's tests. Full
repository checks remain `make ci LANES=all`.

Google UI modules need their external CDN. React playback does not load those
scripts. A module failure offers retry and retains React at the same checkpoint.
Acceptance records asset hashes because the component's behavior can change.

The [baseline frames](../../demo-build/demo-example/03-build/companion-replay/capture-reference/frames.json) covers six
recording-derived shapes. The [15-beat coverage fixture](../../middleware/replay/tests/fixtures/capability-coverage/README.md)
adds the source-confirmed guidance, workflow, reactive, failure and host-owned
surfaces. Select it with
`make replay-dev REPLAY_PACK=middleware/replay/tests/fixtures/capability-coverage`.

Admission distinguishes exact provider/gateway recordings from source-confirmed
Kit and Google module contracts. The saved `docs/reference/google-ui-modules/` research includes real
component observations; it is not necessary to rediscover those fields from a
new conversation. Authored packs and test fixtures do not establish new provider
behavior. Recording imports retain their exact reviewed-byte restriction.

The [pinned source index](../../middleware/replay/recording-shapes/source-index.json)
records source provenance, and [findings](../../.adlc/findings.md) record what Google's
modules were seen to do. The
[Replay EARS register](../requirements/companion-replay.md) tracks current Console
acceptance separately from deferred EXEC adoption and live runtime/Kit status.
