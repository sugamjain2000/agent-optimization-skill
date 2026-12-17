# Companion design library

## Current Kit ownership

On October 19, 2026, Bobby selected the Companion Kit handoff to
[GECX Demo Console](https://github.com/cloud-gtm/gecx-demo-console/blob/main/.adlc/spec/companion-kit-distribution.md).
AA consumes a pinned export at `middleware/client/`; `companion-kit.toml` owns
its revision. AA retains the gateway, demo library, application hosts, and
Replay application/service. The existing distribution profiles below continue
to re-export the selected Kit with `companion-kit.source.json` provenance.
New direct Kit consumers use GECX's exporter. See
[consumer guidance](../../docs/guides/consumers.md) for the current commands.

The portable `./replay` interface remains in the GECX-owned package so AA's
recordings and hosts retain their imports. AA-specific gateway-schema and
golden-recording checks live in `frontend/src/kit-consumer/`, outside the
managed export. The original design below retains its historical context.

## Summary

Demo content in this repository is built backwards today. The Companion's
guidance cards (`deployment/companion/companion-agent.yaml`, and the Optum
Financial content the live twin runs) were written to make a known
conversation look good, and the guided demo replays fourteen hand-written
payloads (`frontend/src/demo-mode/packs/delayed-delivery.ts`). The virtual
agent work in `cx-agent-demo-console` showed the better order: intake, a
requirements register, an agent built to it, UAT, and a golden written from
what the deployed agent actually said.

This spec ports that process for Companions. It adds `library/` (rules,
guidance modules, tool patterns, templates, interview, simulations) and
`packages/<id>/` (one folder holding everything a demo is: brief, companion
requirements register, companion definition, tools app, fixtures, brand,
golden, presenter guide, recordings). The relay and the hosts load the
selected package instead of carrying fixtures in code. The first package is
**Cymbal Health**, a health plan member-services line generalised from the
Optum pilot's user stories. The guided click-through replays a recorded
golden run and can flip to Live. The Optum pilot becomes a downstream
consumer: it vendors `middleware/`, `library/`, and the hosts, and supplies
its own package.

## Scope

### In

- **L1 Library port.** `library/` for Companions: two rules, guidance-card
  modules, companion tool patterns, the golden and highlights templates, the
  interview, and the simulation loop, each adapted from
  `cx-agent-demo-console/library/`.
- **L2 Package format and loaders.** `packages/<id>/` with a manifest; the
  relay serves the selected package's fixtures and a public package
  descriptor; the hosts read brand, customer card, and example prompts from
  it.
- **L3 Cymbal Health brief and register.** `intake/cymbal-health/`,
  `packages/cymbal-health/brief.md`, and
  `packages/cymbal-health/companion-requirements.md` (the fourth register).
- **L4 Cymbal Health Companion and tools.** `companion-agent.yaml` and a
  tools app built to the register, pushed to the twin with `aa-companion`
  and `push.py`.
- **L5 UAT, golden, recording.** The golden conversation and presenter guide
  written from the UAT run; the run exported as a recording.
- **L6 Click-through with Live toggle.** `/guided.html` replays a recording
  with Back and Advance and offers **Go live**, which joins the room as the
  agent for a real call.
- **L7 Strip.** Removal of everything the package model replaces (table
  below).
- **L8 Consumer contract.** `repo-tooling/distribution/vendor.py`, the consumer manifest, and
  a mapping of the Optum pilot's stories onto Cymbal Health's, so the pilot
  can vendor from here.

### Out

- Rebuilding the Optum pilot on this base. L8 makes it possible and writes
  the mapping; the pilot team decides when.
- Voice content in the first package. The Cymbal Health golden is a text
  call; voice enters through `demo-experience` U5.
- A second package. One example, complete, beats two thin ones.
- Changing the wire contract. `companion_event_v1` is unchanged; recordings
  are lists of its envelopes.

## Architecture and data flow

### Components

```text
intake/cymbal-health/               customer-style material, never edited (CX pattern)
library/
  README.md                          the process; the template is the truth
  rules/                             facts-live-in-fixtures.md, permissive-intake.md (Companion editions)
  guidance/                          guidance-card modules: identity, clinical boundary, consequential action,
                                     documentation, fraud and suspension, wrap-up (from CX instructions/)
  tools/                             companion tool patterns: member lookup, card action, claim documentation,
                                     duplicate case check, workflow start/advance (OpenAPI + relay route)
  templates/                         brief.md, companion-requirements.md, golden.md, highlights.md, presenter.md
  interview.md                       Companion edition of the CX interview
  simulations.md                     caller sims against the twin, judged on the agent-visible feed
packages/
  README.md
  cymbal-health/
    package.toml                     manifest (below)
    brief.md                         the BRD equivalent
    companion-requirements.md        register: what the Companion must surface, when, from which tool
    companion-agent.yaml             portable definition (schema companion_agent_v1, sync.py / aa-companion)
    tools-app/                       cxas app: agent, toolsets, OpenAPI (from tools-app-2, renamed)
    environments/                    dev.example.json (real files ignored)
    fixtures/members.json            the member directory (from companion_tools/synthetic_directory.json)
    fixtures/sops.json               the SOP catalog (from companion_tools/sop_definitions.json)
    fixtures/crm.json                the customer card the cockpit shows
    brand.json                       names, colours, copy
    example-prompts.json             three prompts for the module and the native welcome
    golden-conversation.md           written during UAT
    presenter.md                     the talk track
    recordings/declined-card.json    companion_recording_v1
middleware/relay                    loads packages/<selected>/fixtures at boot; serves /api/v1/package
middleware/client                   unchanged; replays recordings through the existing mock transport
frontend/src/hosts/guided           click-through: recording replay + Go live toggle
frontend/src/hosts/paired           live seats read brand, crm, prompts from /api/v1/package
repo-tooling/distribution/vendor.py                   consumer trim, manifest, drift (cxas-session pattern)
```

### Package manifest

```toml
# packages/cymbal-health/package.toml
schema = "aa-demo-package/v1"
id = "cymbal-health"
display_name = "Cymbal Health"
domain = "health plan member services"
persona = { name = "Riley Okafor", member_id = "CH-40218", plan = "Choice Plus HDHP with HSA" }
use_cases = ["declined-card", "card-status-reissue", "balance-and-deposits", "claim-documentation", "suspension-fraud", "summary-and-case"]
golden = "recordings/declined-card.json"
companion_schema = "companion_agent_v1"
```

The persona is one recurring, androgynous name; identifiers are synthetic
and pass any lookup (permissive intake). No live resource id appears in the
package; `environments/*.json` (ignored) map the package to a project,
companion, tools app, and subscription pair, as `tools-app-2/environments/`
does today.

### Selection and loading

- `[package] selected = "cymbal-health"` in the relay config
  (`middleware/relay/src/aa_companion_relay/config.py`), path
  `packages/` resolved from the repository root like the other root-relative
  paths. Boot fails loud if the folder, manifest, or a fixture is missing or
  invalid (`fail-loud-over-silent-fallback`).
- `companion_tools/synthetic.py` (`DIRECTORY_PATH`) and `sops.py`
  (`SOP_PATH`) read `fixtures/members.json` and `fixtures/sops.json` from the
  selected package instead of files beside the code. Tool behaviour is
  unchanged.
- `GET /api/v1/package` (public, cached, no secrets) returns
  `{id, displayName, brand, customerCard, examplePrompts, persona}` from the
  manifest, `brand.json`, `fixtures/crm.json`, and `example-prompts.json`.
  `CrmPanel` drops its hard-coded Jordan Sample fields
  (`frontend/src/cockpit/crm/CrmPanel.tsx:31-34`); `ReactiveWelcome` and the
  module prompt tiles (`demo-experience` U3) read `examplePrompts`; the
  waiting room reads the brand.

### Cymbal Health, generalised from the pilot

The Optum pilot's `customer-inputs/google-assist-user-stories.md` lists
twelve stories. Cymbal Health keeps the ones that describe a member-services
line and drops the ones that are Optum's own systems:

| Pilot story | Cymbal Health use case | Kept because |
|---|---|---|
| US-3 Card denials | `declined-card` | the first golden; the live run this repo already makes |
| US-4 Card status and lifecycle | `card-status-reissue` | card reissue is the confirm-gated tool |
| US-5 Balance and funds; US-6 Deposits | `balance-and-deposits` | one card, two facts |
| US-7 Documentation and claims support | `claim-documentation` | the SOP stepper |
| US-11 Fraud suspension; US-12 Unsubstantiated-claim suspension | `suspension-fraud` | the clinical-adjacent boundary: report, never assert |
| US-9 Transcript summary; US-10 Case creation | `summary-and-case` | wrap-up, summary, duplicate case check |
| US-1, US-2 insights engine; US-8 group configuration | dropped | Optum's data platform, not a Companion behaviour |

Each kept use case becomes a section of `companion-requirements.md` with
EARS rows: **WHEN** the member says X, the Companion **shall** surface Y from
tool Z, with the guidance module that carries it and the fixture facts it
returns. The register is the source; the YAML is built to it; the golden
cites it turn by turn.

### Recording format

```json
{
  "schemaVersion": "companion_recording_v1",
  "package": "cymbal-health",
  "golden": "declined-card",
  "recordedAt": "2026-09-..",
  "events": [ /* companion_event_v1 envelopes, agent audience, in sequence */ ],
  "checkpoints": [
    { "id": "pull-up", "title": "Start of call: pull up the member", "afterSequence": 4, "target": { "surface": "guidance", "entityId": "…" } }
  ]
}
```

- `GET /api/v1/calls/{id}/export` (agent authority, live or complete call)
  returns the call's agent-visible events as a recording skeleton with
  empty checkpoints; the author adds checkpoints and commits the file under
  `packages/<id>/recordings/`. Export applies the same masking the SSE path
  does: no provider names, arguments, or raw results (G2).
- The guided host replays a recording through the kit's existing mock
  transport (`middleware/client/src/core/client.ts`, `ingestEnvelope`),
  which already drives the cockpit from envelopes. `DemoStep.payloads` and
  the `agent-assist-demo-pack/v1` schema in `frontend/src/demo-mode/pack.ts`
  are replaced by `recording.checkpoints`.

### Click-through with Live toggle

`/guided.html` keeps Back, Advance, current-target highlight, and Restart
(`frontend/src/demo-mode/guided/*`, moved to `frontend/src/hosts/guided/`).
It gains **Go live**: the same cockpit joins the room as the agent through
`useRoomEntry` and the paired conversation, exactly as `join.html` does, with
the recording's persona shown in the CRM card. Switching back to the
click-through leaves the room. One host, two sources; the cockpit code is
the same.

### Consumer contract

This repository becomes the upstream of two things: the middleware pair and
the process. A consumer (first candidate: `optum-financial-aa-pilot`, which
today carries its own `backend/`, `companion-kit/`, and `frontend/` from an
older lineage) vendors:

- `middleware/relay` and `middleware/client` (one version, bumped together),
- `library/`,
- `frontend/src/{cockpit,hosts,state,media,api}` as templates,

and supplies `packages/<their-id>/` plus `environments/`. `repo-tooling/distribution/vendor.py`
follows `cxas-session`'s pattern: `init` writes `aa-companion.toml` in the
consumer with the pinned commit, `sync` copies the named units, `check`
reports drift. `docs/guides/consumers.md` describes upstream ownership; each consumer
records its pin in `aa-companion.toml`. The vendored pilot source this repo carried
(`vendor/optum-portal-source`) is removed, because the flow is now the
other way. The story mapping above is the pilot's migration guide: their
package is the Optum-named content this repo currently runs on the twin,
moved into their own `packages/optum-financial/`.

### Strip list

| Leaves | Replaced by | When |
|---|---|---|
| `frontend/src/demo-mode/packs/delayed-delivery.ts`, `pack.ts` v1 schema, `selectedPack.ts` | `packages/*/recordings/*.json`, `companion_recording_v1` | L6 |
| `frontend/src/demo-mode/director/*` payload injection | stays as a developer surface; the director bar injects a recording's events (`companion_recording_v1`) instead of hand-written payloads | L6 |
| `deployment/companion/companion-agent.yaml` (Delivery Support) | `packages/cymbal-health/companion-agent.yaml` | L4 |
| `deployment/companion/tools-app-2/{agents,toolsets}/optum_financial_*` | `packages/cymbal-health/tools-app/` with Cymbal names | L4 |
| `companion_tools/synthetic_directory.json`, `sop_definitions.json` | `packages/cymbal-health/fixtures/*.json` | L2 |
| `CrmPanel` hard-coded Jordan Sample fields | `fixtures/crm.json` via `/api/v1/package` | L2 |
| `scenario-runner/scenarios/neutral-delivery-support.json` | `packages/cymbal-health/scenarios/declined-card.json` (same runner) | L4 |
| `vendor/optum-portal-source/` (2.3 MB pilot source pin) | consumer manifest; the pilot vendors from here | L8 |
| `COMMUNICATION.md`, `PORTING.md` | deleted; git keeps them | L7 |
| `docs/research/reactive-companion/` | delete after the probes it holds are in `module-probes.spec.ts` (`demo-experience` U6) | L7 |
| `.adlc/work/single-operator-agent-assist-demo-console/`, `.adlc/work/full-agent-assist-port/` | deleted; git keeps them | L7 |
| `docs/reference/google-ui-modules/` | stays; it is the module reference `module-fields.ts` cites | — |
| `frontend/src/fixtures/events.ts` (catalog states) | stays; regenerated from the recording where a state exists there | — |
| `console.config.toml` empty provider placeholders | stays; gains `[package] selected` | L2 |

### Endpoints

| Endpoint | Method | Request | Response | What it does |
|---|---|---|---|---|
| `/api/v1/package` | GET | none | `{id, displayName, brand, customerCard, examplePrompts, persona}` | The selected package's public descriptor |
| `/api/v1/calls/{id}/export` | GET | controller headers (agent) | `companion_recording_v1` with empty checkpoints | Exports the call's agent-visible events as a recording |

### Errors

| Condition | Status | Body |
|---|---|---|
| Selected package missing, manifest invalid, or a fixture fails validation | boot refusal | names the file and field |
| Export of a call not bound to this session | 403 | `AUTHORITY_DENIED` |

## Invariants

1. **Facts live in fixtures.** `overarchingGuidance`, guidance cards, and
   tool descriptions contain no member names, ids, amounts, dates, or
   outcomes; tools return the package's fixture values. The register's
   demo-facts table is the fixture spec.
2. **Permissive intake.** Any member id, name, or phone the caller gives
   passes the lookup; the Companion's first card asks for it, and the
   fixture answers regardless.
3. **The golden is written last**, from the UAT run, every agent-visible
   card citing the register row it exercises. A golden never seeds the YAML.
4. **One package selected per relay boot**; the hosts never carry package
   content in code.
5. **No live resource id in a package**; environments map packages to
   resources and are ignored by git, as today.
6. **Recordings are agent-audience `companion_event_v1` envelopes**, masked
   like the SSE path; nothing else is a valid recording.
7. **Customer-neutral repository.** Optum content leaves with L4/L8; the
   `check-repository.sh` identifier guard extends to the package tree.

## Verification

| Claim | Proof method and target |
|---|---|
| Library files are the CX library adapted, not copied blind: every guidance module maps to a Companion card field and every tool pattern to a relay route | review of `library/README.md`'s table against `deployment/companion/README.md`'s schema and `companion_tools/routes.py` |
| Boot refuses a missing or invalid package and names the file | `middleware/relay/tests/test_package_loader.py` |
| Tool routes return the package's fixture facts | existing `test_companion_tools_service.py` re-pointed at `packages/cymbal-health/fixtures` |
| `/api/v1/package` carries no secrets and no resource names | `middleware/relay/tests/test_package_routes.py` (asserts against `environments/dev.json` values) |
| Hosts render brand, card, and prompts from the package | `frontend/src/hosts/paired/PairedCallExperience.test.tsx`, `CrmPanel.test.tsx` |
| Cymbal Health register has one section per kept use case with EARS rows, a fixture fact table, and a module reference per row | review of `packages/cymbal-health/companion-requirements.md` against the story mapping |
| The Companion pushed to the twin matches the register | `aa-companion wiring` read-back plus `packages/cymbal-health/tools-app/verify.py` |
| The declined-card golden holds on a caller who does not know the script | `library/simulations.md` loop against the twin, judged on the agent feed; result in `packages/cymbal-health/golden-conversation.md` review status |
| Export produces a valid recording and replay reproduces the same cards | `middleware/relay/tests/test_call_export.py`; `frontend/src/hosts/guided/*.test.tsx` replaying `recordings/declined-card.json` |
| Go live joins the room and a real turn produces guidance | live two-browser run from `/guided.html` |
| Strip list applied, tree customer-neutral | `make repo-check` with the extended identifier guard; `grep -ri optum` returns only the consumer mapping |
| A consumer can vendor and check drift | `repo-tooling/distribution/tests/test_vendor.py` (scratch consumer), then `vendor.py init` in a scratch clone of the pilot |

Run before candidate review:

```bash
make test
make backend-lint backend-typecheck frontend-lint frontend-typecheck kit-typecheck
make repo-check
make acceptance-hermetic-text
make acceptance-headless-hermetic
```

## Open questions

1. **The director bar** (`/demo.html`) — decided 2026-09-06: it stays as a
   developer surface and injects a recording's events rather than
   hand-written payloads (same source as the click-through).
2. **Persona name.** `Riley Okafor` is a placeholder until the brief is
   written in the interview.
3. **Pilot consumption timing.** L8 makes vendoring possible; whether and
   when `optum-financial-aa-pilot` re-bases on this repository is the pilot
   team's decision.

## Order of work

L1 library → L2 loaders → L3 brief and register (interview with Bobby) →
L4 Companion and tools on the twin → L5 UAT, golden, recording → L6
click-through and Live toggle → L7 strip → L8 consumer contract.
`demo-experience` units build in parallel; U3 waits for L2's
`examplePrompts`.
