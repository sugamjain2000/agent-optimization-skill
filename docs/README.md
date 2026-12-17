# Companion source map

Agent Assist Demo Console owns its console, gateway, and Companion Replay
application/service. [GECX Demo Console](https://github.com/cloud-gtm/gecx-demo-console/tree/main/companion-kit)
owns Companion Kit; this repository consumes the source revision in
`companion-kit.toml`. The [consumer guide](guides/consumers.md) gives refresh
and drift commands.
EXEC owns the executive journey, customer conversation capture and opening,
brand packs, and Insights. EXEC now consumes the pinned Replay distribution;
[the Replay run](../.adlc/work/companion-replay/BUILD.md) links technical proof and
remaining transport, container and human acceptance.

Use this index before adding a contract, researching a shape, or starting work
that may already have an implementation. Each subject below has one owner;
the linked files provide detail and evidence without creating another ledger.

The tree is bucketed by kind: `requirements/` holds the binding registers,
`reference/` holds how things work and their evidence, `guides/` holds how to
run, build and ship, `specs/` holds design records, and `research/` holds
probes. Nothing else sits at this level — a loose file at the root of `docs/`
is a placement mistake.

## Requirements and current work

| Subject | Master source |
|---|---|
| Reusable Agent Assist demo experience | [Requirements template](../demo-build/02-spec/requirements.md): draft customer and standing tables, awaiting review |
| Replay service, player, authoring and downstream acceptance | [Replay EARS register](requirements/companion-replay.md) |
| Observed provider and Google module behavior | [Provider contract](requirements/provider-contract.md) |
| Full live gateway obligations | [Gateway requirements](requirements/gateway-requirements.md) |
| Shared client and live-host obligations | [Frontend requirements](requirements/frontend-requirements.md) |
| Shared cockpit layout and interactions | [Cockpit presentation requirements](requirements/cockpit-presentation.md) |
| The delivered contract — surfaces, cockpit, Companion Replay, cues, features, fixtures, consumption rules | [Consumer contract](requirements/consumer-contract.md) (ships inside `replay-hosts` as `contract/consumer-contract.md`) |
| A live demo Companion's intended behavior | Its demo requirements, such as [Cymbal Health](../demo-build/demo-example/02-spec/requirements.md) |
| Active Console execution | [Tenant & Workflows reconciliation](../.adlc/work/tenant-and-workflows-reconciliation/BUILD.md) and [Replay run](../.adlc/work/companion-replay/BUILD.md); other work is indexed in the [roadmap](../.adlc/roadmap/ROADMAP.md) |
| EXEC adoption and customer-stage acceptance | [EXEC Replay run](../../gecx-executive-demo/.adlc/work/companion-replay/RUN.md) and the EXEC column of the Replay EARS register |

Replay completion and live-runtime completion are separate. Requirements keep
their status in their owning register. Plans, source inventories and verification
records link to that status rather than maintaining copied counts.

## Contracts and previously established behavior

| Question | Read first | Implementation or supporting sources |
|---|---|---|
| How do tool calls and workflows flow through the system? | [Workflows and tools reference](reference/workflows-and-tools/README.md) | [Tool calling](reference/workflows-and-tools/tool-calling.md), [workflow state](reference/workflows-and-tools/workflow-state.md), [production architecture](reference/workflows-and-tools/workflows-prod.md), [open questions](reference/workflows-and-tools/open-questions.md), [`live_uim_workflow.py`](../verify/live_uim_workflow.py) |
| What events does the browser consume? | [Canonical event contract](reference/event-contract.md) | [Kit types](../middleware/client/src/core/types.ts), [Python mirror](../middleware/gateway/src/companion_gateway/events/models.py), [canonical reducer](../middleware/client/src/core/canonical-reducer.ts) |
| How do Google modules receive events and call Dialogflow? | [UIM transport](reference/uim-transport.md) | [Gateway notifier/proxy/token](../middleware/gateway/src/companion_gateway/uim), [replay-local runtime](../middleware/replay/src/companion_replay/uim_runtime), [kit connector](../middleware/client/src/uim) |
| How does canonical state reach Google modules? | [Module research index](reference/google-ui-modules/README.md) | Provider-shaped notifier envelopes per [UIM transport](reference/uim-transport.md); [machine-derived field reference](reference/google-ui-modules/shape-reference.md) |
| How does a deployment compose its cockpit surface? | [UIM transport — surface composition](reference/uim-transport.md#surface-composition-the-gecx-indexhtml-metas) | [`[surface]` config](../console.config.toml), [stamper](../middleware/gateway/src/companion_gateway/surface.py), [`surfaceFlags()`](../frontend/src/hosts/replay/surfaceFlags.ts) |
| Which module fields actually render? | [Payload minimums and live corrections](reference/google-ui-modules/ui-module-payloads.md) | [Grounding](reference/google-ui-modules/knowledge-and-grounding.md), [workflows](reference/google-ui-modules/workflows.md), [tools](reference/google-ui-modules/tools.md), [reactive chat](reference/google-ui-modules/reactive-chat.md) |
| Why did a field or interaction behave unexpectedly? | [Provider contract](requirements/provider-contract.md) | [QA findings](reference/qa-log.md), [findings](../.adlc/findings.md) |
| What did reactive provider probes establish? | [Reactive spike findings](research/reactive-copilot-spike.md) | [Probe sources and saved responses](research/reactive-companion) |
| Which shapes may authored Replay use? | [Replay admission catalog](../middleware/replay/recording-shapes/README.md) | [Catalog](../middleware/replay/recording-shapes/catalog.json), [pinned source index](../middleware/replay/recording-shapes/source-index.json) |
| What is the portable recording format? | [Recording contract](../middleware/gateway/src/companion_gateway/calls/recording.py) | [Client validation](../middleware/client/src/core/recording-schema-validator.ts), [recording tests](../middleware/client/tests/recording-schema.test.ts) |

The current provider register and later verified corrections take precedence
over old research prose. For module field names, use the machine-derived
reference and current adapter. A decoded field does not necessarily render;
a renderer accepting a payload does not prove that a live provider emits it.
Authored examples remain labelled scripted. The pinned recordings and
contracts under `middleware/replay/recording-shapes/sources/` stay exact copies
of their sources and are never edited as current documentation.

## Implementation and authoring

| Area | Owned source and entrypoint |
|---|---|
| Full Companion runtime | [gateway](../middleware/gateway), [client](../middleware/client) |
| Customer tenant auth, Backplane `A1`–`A10` readiness, and QA Judge | [tenant access](../middleware/gateway/src/companion_gateway/access/tenant.py), [backplane](../middleware/gateway/src/companion_gateway/backplane), [judge](../middleware/gateway/src/companion_gateway/judge), [`BackplaneView`](../frontend/src/hosts/paired/BackplaneView.tsx) |
| Replay compiler and immutable service | [Replay service](../middleware/replay/README.md), [usage](guides/companion-replay.md) |
| Shared cockpit and player | [CockpitView](../frontend/src/cockpit/CockpitView.tsx), [RecordingPlayer](../frontend/src/hosts/guided/RecordingPlayer.tsx), [Replay host](../frontend/src/hosts/replay) |
| Reusable demo content & Cymbal vertical seeds | [Reusable assets](../demo-build/reusable-assets/README.md), [Cymbal brands](../demo-build/brands), [live package contract](guides/demo-build.md) |
| Scripted Replay authoring | [New-story procedure](guides/companion-replay.md#create-a-new-click-through-story), [Recording-derived baseline](../demo-build/demo-example/03-build/companion-replay/capture-reference/README.md), [contract coverage pack](../middleware/replay/tests/fixtures/capability-coverage/README.md) |
| Consumer distribution and generated projections | [Consumer guide](guides/consumers.md), [source-owned vendor tool](../repo-tooling/distribution/vendor.py) |
| Runtime state and retention | [State and persistence](reference/state-and-persistence.md) |
| EXEC customer transport, capture, opening and Insights | [EXEC documentation](../../gecx-executive-demo/docs/README.md) |

The Replay service is the compiler's canonical home. EXEC's old server player
and local Kit were removed after both actual renderers passed the replacement gate. The customer gateway
has a separate upstream and lifecycle; it does not become part of Companion
Replay. Shared design tokens keep their existing upstream ownership.

## Verification and history

Use [Makefile](../Makefile) for the standing suite: `make check` runs the lanes
a change touches, and needs nothing running. A check that needs a browser, a
live agent or a deployed revision is a script in `verify/` at the repo root,
run on its own. Verification is a Verified line on the requirement row, and
[findings](../.adlc/findings.md) record what a Google service actually did.
Live release and deployment proof stay in the live requirements and
[deployment guide](guides/deployment.md).

[Source consolidation assessment](../.adlc/roadmap/companion-source-consolidation.md)
records the dated two-repository audit and intentional copy boundaries; the
current Replay run records completed consumer removal.
[Specification index](../.adlc/spec/README.md) and [earlier requirement designs](specs/README.md)
preserve decisions and provenance.
Their old state descriptions do not override current requirements or source.

[Current-build loading and commands](guides/demo-build.md) describe the three build areas and browser content paths.
[Demo configurations](guides/demo-configurations.md) maps demo situations to the
knobs that compose them (seating × assist source × modality) and names the
gaps — the mic switcher, Playwright substrate, and consumer cue-bundle
authoring.
