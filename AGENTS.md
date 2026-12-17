# Agent Assist Demo Console instructions

Apply the workspace `/Users/loso-mac/devdrive/Projects/AGENTS.md` rules before working here.
This repository owns the shared Agent Assist console, gateway, and independent
Companion Replay application/service. GECX Demo Console owns Companion Kit;
`middleware/client/` is its pinned consumer, recorded in `companion-kit.toml`.
Develop reusable Kit changes upstream, then refresh through
`repo-tooling/distribution/companion-kit.py`. Work in another customer repository or a
cloud deployment requires authority for that target.

## Repository map

- `demo-build/`: customer workflow, from `01-intake` and `02-spec` through
  `03-build`, `04-review` and `05-deploy`.
- `frontend/` and `middleware/`: shared application code.
- `repo-tooling/checks/` and `repo-tooling/distribution/`: repository checks
  and consumer exports, invoked through Makefile.
- `docs/README.md`: source map for contracts, requirements and references.
- `.adlc/spec/` and `.adlc/roadmap/ROADMAP.md`: platform design and work tracking.
- `docs/guides/consumers.md`: upstream ownership, distribution and source provenance.

## Demo authoring

Follow `demo-build/README.md`: intake → requirements → supported design →
`02-spec/presenter.md` → adversarial script review → implementation → rehearsal. Keep one presenter script;
review observations belong in `04-review/`. Build files implement that script.

Use the established authoring filenames: `02-spec/presenter.md`, and Replay
`manifest.json`, `frames.json`, `playback.json`, `checklist.json` for workflows,
and `replay-library.json`. Use these names consistently in instructions and
new builds. Do not rename them or introduce alternate names without an explicit
user decision. Existing wire fields and pinned compatibility fixtures retain
their contract names.

Keep the three build areas: `front-end`, `live-companion` and `companion-replay`.
The default build is `demo-build/03-build`; select another with
`CONSOLE_BUILD_DIR` or Make's `BUILD_DIR`. Do not restore customer-package selection.

The main build area must retain the complete fresh scaffold: blank templates,
configure folders, neutral tools app and shared push tooling. Populated fictional
content belongs in `demo-build/demo-example/`, which mirrors the numbered stages.
Do not require copying the example back to begin a customer build.

Live inputs belong in `live-companion/configure/` (versions, guidance, knowledge,
tools app and environments); Companion Agent push/publish, immutable versioning,
4-point `doctor`, reconstructed prompt inspection, stateless CES tool testing, and
3-Actor evaluations are managed by **`companion-sdk`** (`~/Projects/tooling/companion-sdk`,
documented in `live-companion/push/README.md`). Customer deployment instructions belong in `05-deploy/`.

Optional instruction, guidance and tool patterns belong in
`demo-build/reusable-assets/`. Design guidance belongs in `02-spec/`, build
instructions in `03-build/` and conversation review in `04-review/`.
Do not create a separate library of navigation pages or a second status ledger.

Keep this upstream template customer-neutral. Customer discovery, requirements,
knowledge, captures and deployed resource identifiers remain in customer repos;
use fictional Cymbal content for worked examples.

## Contracts and presentation

Follow the shared [cockpit presentation requirements](docs/requirements/cockpit-presentation.md).
Discuss unresolved choices with Bobby; update that document without copying it.

Consult `docs/README.md` before adding a contract or repeating shape research.
Replay requirements remain separate from live runtime and Kit requirements.
Replay admission data belongs in `middleware/replay/recording-shapes/`;
its pinned recordings and contracts in `sources/` must remain byte-identical. Preserve story UUIDs
and recording wire fields.

Google module references live in `docs/reference/google-ui-modules/`; archived
reactive probes live in `docs/research/reactive-companion/`. The headless runner
implementation lives in middleware, with usage in `demo-build/04-review/live-companion.md`.
Do not recreate root scripts, research or runner navigation folders.

Provider schemas are documented in `docs/requirements/`. Do not guess fields;
unrecognized content maps to typed `unsupported` status. The browser receives
typed, privacy-safe events, never raw provider payloads, credentials or full
provider resource names. Audio is never durable.

Preserve the cockpit styling. Use the vendored GECX design-system artifacts;
do not author raw brand values locally. Review visual changes in the fixture
catalog before the live console. Missing tokens belong in the design-system
source. Proactive means unprompted assistance; reactive means the agent asks
and the Companion responds. Build components with stock shadcn/ui defaults on
neutral tokens; apply the vendored theme through its theme classes.

## Runtime and verification

Use Python/FastAPI/Pydantic with `uv`, and React/TypeScript/Vite with fnm-managed
Node and npm. Keep dependency manifests and lockfiles committed. Keep the full
console as one same-origin FastAPI/React deployment artifact.

Local runs need no credentials:

- `make offline` — hermetic: synthetic provider, paired + presenter runtimes,
  and the real Google UI module (the proxy's Dialogflow-shaped reads are
  answered by a canned upstream). Everything works except a real provider
  round-trip.
- `make dev` — live Dialogflow through ADC: set `[provider]` in
  `console.config.toml` (or `CONSOLE_CONFIG`) and `gcloud auth
  application-default login` first.
- `make replay` — standalone Replay packs on :8182.

To exercise a `[surface]` permutation, edit `console.config.toml` and restart
the backend; the gateway-stamped pages and the Vite dev server resolve the same
`gecx:*` metas (the dev server fetches `/api/v1/surface/metas`). With
`[paired] enabled` on loopback + memory storage the signing key is generated
per process — `CONSOLE_SESSION_SIGNING_KEY` is required only for hosted or
durable deployments. Twilio needs `CONSOLE_TWILIO_*` and fails closed without
it.

Stable behavior belongs in typed checked-in configuration; secrets and deployment
overrides stay outside Git. Keep the default `console.config.toml` on memory
storage with an empty Firestore project and paired mode disabled. Hosted paired
operation starts from `configs/leave-behind.example.toml` with deployment-owned
settings. Read `docs/reference/state-and-persistence.md` before changing storage or topology.
Memory deployments require one worker, one instance and one revision without a
traffic split; affinity does not make memory durable or fan-out multi-instance safe.
Text and voice remain supported paths; voice routes one microphone to exactly
one participant stream at a time. The standalone presenter has no pairing
requirement; the paired host is one room with Caller and Agent roles.
Protect cloud access at the edge: public anonymous traffic must not create
billable Agent Assist conversations by default.

Checks run in lanes, one per package. `make check` runs only the lanes the diff
against `origin/main` touches (`BASE_REF` changes the base); `make ci` also
installs locked dependencies and builds the frontend when its lane runs.
`LANES=all` runs every lane.

| Change under | Lanes |
|---|---|
| `docs/`, `.adlc/`, top-level Markdown, demo authoring prose | `repo` |
| `frontend/` | `repo frontend distribution` |
| `middleware/client/` | `repo kit frontend distribution` |
| `middleware/gateway/`, `middleware/replay/`, other `demo-build/`, root files | every lane |

While editing, run only the test you are changing, for example
`cd middleware/gateway && uv run pytest tests/test_x.py -k name` or
`npm --prefix frontend test -- src/x.test.tsx -t "name"`. Run a package's lane
once before calling it done (`make check LANES=kit`), and `make check` then
`make ci` once per candidate, not after each edit.

A check that needs something running — a browser, a live agent, a deployed
revision, credentials — is one script in `verify/` at the repo root, run by its
own Run line and never from `make`. Verification is written as a Verified line
on the requirement row: the check that ran, what happened, and the record it
points at. What a Google service actually did goes in `.adlc/findings.md`.
Screenshots, media and output dumps are not committed; the standard is
`/Users/loso-mac/devdrive/Projects/tooling/loso-builds/work-system/standards/verification.md`.
with no assistant attribution.
