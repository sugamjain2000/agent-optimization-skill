# Repository navigation assessment

Assessed 2026-09-09 for Bobby's concern that the repository root does not make
it clear how to build a demo or where its material belongs. This is a source
and documentation assessment, not runtime certification or an approved move plan.

Observed source: `075bd07f2fa5c14c57bacebadfde5856a179d4a1` on
`integration/full-agent-assist-port`. The requirements draft and its two index
edits were already uncommitted and remain intact. No application files moved.

## Current map

| Job | Current locations |
|---|---|
| Supply and author demo material | `intake/`, `library/templates/`, `library/guidance/`, `library/tools/`, `packages/` |
| Run an authored Replay | `make replay-build`, then `make replay-dev` or `make replay-library-dev`; `middleware/replay/`, `frontend/` |
| Run or develop the full console | `make dev-backend` and `make dev-frontend`; `middleware/relay/`, `middleware/client/`, `frontend/` |
| Inspect contracts, research and evidence | `docs/`, `docs/reference/google-ui-modules/`, `spikes/`, `library/recording-shapes/` |
| Configure, deploy, verify and distribute | `console.config.toml`, `configs/`, `deployment/`, `scripts/`, `scenario-runner/`, `Makefile` |
| Find design and work history | `.adlc/`, `docs/specs/`, `docs/guides/consumers.md` |

## Findings

| Finding | Evidence / state | Effect | Next decision or check |
|---|---|---|---|
| Root onboarding follows construction history rather than the operator's task. | `README.md` introduces the paired leave-behind before everyday use; its Start here lists specs, extraction assessment, roadmap and baseline. **TRACED**, intent/source. | A demo author must understand prior migrations before finding authoring instructions. | Make the root README the human entry point for building a demo, running one, or changing shared code. |
| The demo-content directory has two formats but its index describes only one. | `packages/README.md` calls `package.toml` the required manifest; the tree also has seven Replay `manifest.json` files. **TRACED**, source/state. | Authors cannot tell which starter and procedure apply. | Give each demo an obvious type, entry document and linked authoring path; update the common index. |
| Intake has no orientation file, and reusable authoring material is mixed with compiler evidence. | No `intake/README.md`; `library/` holds both templates/guidance and `recording-shapes/`. **TRACED**, source/state. | The place to put a script and the place to edit requirements are not apparent. | Give intake a short instruction file; distinguish editable authoring material from machine-consumed contracts. |
| Technical references and historical procedures compete with current instructions. | Research has root `docs/reference/google-ui-modules/` and `spikes/`; `demo-build/04-review/live-companion.md` still gives a hosted command using `backend` and `console.acceptance.headless`, while Makefile uses `middleware/relay` and `aa_companion_relay.acceptance.headless`. **TRACED**, source/intended runtime. | Names and commands make older layouts look current. | Consolidate reference navigation and reconcile runnable examples against their actual commands. |
| Physical source moves affect distribution and builds. | `repo-tooling/distribution/vendor.py`, `repo-tooling/distribution/replay-hosts-files.json`, `frontend/package.json`, `frontend/vite.config.ts` and Makefile encode `library/`, `frontend/` and `middleware/` paths. **TRACED**, source/external contract. | A cosmetic rename alone can break future Kit/Replay imports or local builds. | Trace and update those references in any accepted migration; preserve old consumer pins and verify new archive exports. |

## Path and evidence limits

Authoring was traced from the root README to the library template and package
formats. Local run paths were traced from Makefile to frontend scripts and the
two service entrypoints. Consumer publication was traced to the Git-archive
vendor mappings; moving working files does not update a committed consumer pin.
No server, deployment, provider, credentials or customer state was inspected.
Runtime and external deployment equivalence are **UNVERIFIED** and unnecessary
for the navigation findings. No build or acceptance test was run for this audit.

## Recommended direction

Organize the human entry point around a demo's lifecycle: intake, requirements,
build, run and review. Clearly separate that working material from shared
software and reference/history. First settle the intended root map and update
onboarding; then move directories only with their imports, build configuration,
consumer mappings and affected verification. Keep one requirements template and
existing proof owners. The decision is the author-facing organization, not a
change to the separation between full Companion Kit and Companion Replay.

## Library adversarial review — 2026-09-09

The library mixes reusable authoring inputs, a particular healthcare demo's
design, proposed tooling, and machine-consumed Replay evidence. Moving the
whole directory would preserve that confusion. The dispositions below are
recommendations; this review does not move or delete library files.

### Findings

| Finding | Source evidence | Consequence / recommended correction |
|---|---|---|
| The old highlights checklist still controls authoring. | `templates/highlights.md` says none of its six highlights is optional scaffolding; `interview.md`, `templates/brief.md`, `templates/golden.md`, `templates/presenter.md`, and `README.md` route authors through that checklist. | Remove the checklist and its cross-references from active authoring. Trace the story and rehearsal to the approved requirements instead. This does not mean removing the unrelated `highlight` field from Replay's data contract. |
| A healthcare example is presented as a universal starter. | `guidance/cold-open.yaml` and `guidance/wrap-up-and-summary.yaml` require exactly one of each in every package. The guidance collection and tool patterns center on member lookup, claims, clinical boundaries, suspension and card actions. | Keep domain content as optional examples. Remove universal opening, closing and boundary-card mandates. Reusable patterns should follow the chosen requirements rather than add requirements of their own. |
| Intake guidance contradicts the actual lookup. | `rules/permissive-intake.md` promises any ID matching the format resolves to the happy-path fixture. `MemberDirectory.for_member` in `middleware/relay/src/aa_companion_relay/companion_tools/models.py` uses exact equality; `CompanionToolService.get_member_context` in `service.py` returns `not_available` for a missing member. `rules/facts-live-in-fixtures.md` itself describes the unknown-ID fallback. | Remove the blanket permissive-intake rule. Document the supported fixture identifiers and fallback for the relevant example. Any future permissive lookup would be an explicit implementation choice. |
| A suggested configuration change is rejected by the supported source schema. | `guidance/README.md` permits an author to add `AGENT_MESSAGE` with a documented reason. Both `CompanionSource` and `_ProviderSkill` in `deployment/companion/sync.py` restrict the field to `Literal["CUSTOMER_MESSAGE"]`. | Correct the authoring guide to the supported schema. A provider observation does not make an unsupported configuration authorable through the current sync tool. |
| The review process depends on an unimplemented simulation design. | `simulations.md` introduces a model caller and judge, then explicitly says neither runs in this repository. It prescribes an archetype matrix and 30–40 simulations. The actual headless runner submits fixed turns and checks event categories. Its hosted example also uses the obsolete `backend` / `console.acceptance.headless` path. | Put current rehearsal and acceptance steps in `demo-build/04-review/`. Preserve any still-useful future simulation design in the existing design/work area; remove it as a prerequisite to building a demo. |
| The library overstates readiness and platform defaults. | `README.md` describes snippets as verified; YAML snippets are marked draft. `interview.md` treats particular identity, confirmation and wrap-up behaviors as already available for every Companion. `tools/` contains Markdown patterns and behavioral notes, not executable tools. | Distinguish example configuration, source-supported interfaces and observed behavior. Point runnable examples at their actual package and implementation instead of presenting all prose snippets as ready-to-copy integrations. |
| The reusable capability coverage is uneven. | The new requirements template names knowledge answers, process guidance, tools, workflows and Reactive Companion. Most library assembly instructions still concern the healthcare proactive-guidance/tool recipe. | Add concise links or patterns for knowledge and Reactive Companion using existing implementation and technical references. This is an authoring/navigation gap, not evidence that those runtime features are absent. |
| Recording shapes are a build dependency with protected provenance. | `middleware/replay/src/aa_companion_replay/evidence.py` and `contract_evidence.py` read and hash-check catalog evidence. The relay loader, Replay packaging, Makefile, frontend Playwright configs, tests and `repo-tooling/distribution/vendor.py` encode the current location. | Move this bundle with its compiler ownership in a coordinated path migration. Preserve snapshot bytes and hashes; source snapshots that resemble duplicate code are intentional evidence, not files to deduplicate against current code. |

### Proposed disposition of the full library inventory

| Current content | Disposition / destination |
|---|---|
| `README.md` | Rewrite as a short index for the retained `demo-build/library/`; use `demo-build/README.md` as the single lifecycle entry point. |
| `interview.md` | Simplify into intake guidance under `demo-build/01-intake/`. Remove highlights selection, healthcare assumptions and claims that every Companion has the example's configured behaviors. |
| `templates/companion-requirements.md` | Make the approved customer/standing template the canonical starting document in `demo-build/02-spec/requirements.md`; update links and retain the agreed title, build-status bullets, empty customer row and requirement references. Do not keep a competing copy in the library. |
| `templates/brief.md` | Merge useful customer context into intake and spec/design; retire the extra mandatory brief artifact and its duplicate requirements/facts ownership. |
| `templates/highlights.md` | Remove from active authoring, including dependent coverage tables and instructions. Git history preserves the retired approach. |
| `templates/golden.md` | Split its two meanings: an authored Replay story belongs in `03-build/replay/`; an observed live conversation/rehearsal belongs in `04-review/`. Retain only a useful neutral template and link the actual Replay authoring guide. Do not require live UAT before scripting a Replay. |
| `templates/presenter.md` | Keep a small optional presenter template in `demo-build/library/templates/`, tied to requirements and the authored story. Remove its dependency on the highlights coverage table. |
| `rules/facts-live-in-fixtures.md` | Keep the single-source-of-facts principle, rewrite under `demo-build/library/` to account for knowledge sources, live tool fixtures and authored Replay data. The member-directory schema is an example, not the universal data model. |
| `rules/permissive-intake.md` | Retire as a universal rule. Correct the relevant healthcare example's identifier behavior and fallback documentation. |
| `guidance/README.md` and all seven YAML snippets | Extract only genuinely reusable optional patterns into `demo-build/library/live/`. Put healthcare-specific variants with `demo-build/demo-examples/cymbal-health/` when the old package is reorganized. Remove every-package mandates and align schema instructions with `sync.py`. |
| `tools/README.md`, `member-lookup.md`, `card-action-confirm-gated.md`, `claim-documentation-sop.md`, `duplicate-case-check.md` | Keep generic integration patterns under `demo-build/library/live/`; place domain implementations with the healthcare example. Link runnable OpenAPI and relay code rather than maintaining a second purportedly complete implementation in Markdown. |
| `tools/caller-details.md`, `emotion-register.md`, `multi-intent.md`, `identity-gate-enforcement.md` | Consolidate useful, current behavior notes into the existing technical reference area under `docs/`; retain dated observations as such. Remove repetitive CX comparisons and obsolete claims from the authoring path. |
| `simulations.md` | Replace the active workflow with supported steps in `04-review/`; retain future caller/judge design only in the existing design/work area if it remains wanted. |
| Entire `recording-shapes/` bundle: README, catalog, source index, capability evidence, capture and seven contract snapshots | Move intact to `middleware/replay/recording-shapes/`, updating consumers together. Keep provenance attached to the catalog. Link its supported shapes from the authoring guide rather than making authors browse evidence snapshots. |

The intended remainder of `demo-build/library/` is small: optional reusable
templates and patterns, with live/Replay implementation details separated only
where necessary. Shared experience requirements remain together in `02-spec/`.
Completed demos belong in `demo-examples/`, and runtime contracts belong with
the runtime that consumes them.

### Verification and implementation order

This review read the authoring documents/snippets and traced the relevant code
and path consumers. It did not re-certify provider behavior or replay every
saved observation. The evidence snapshots were inventoried and their loader
and hash-validation paths inspected, not independently re-audited for semantic
correctness. No application code or library content was changed by this review.

Clean up active authoring instructions first, then relocate the retained
templates/patterns and update links. Coordinate domain-example moves with the
planned package reorganization. Move the Replay evidence bundle separately,
with affected compiler/service tests, frontend Replay checks, package contents
and vendor export checks. Existing downstream pins remain historical until an
explicit consumer update.

## Layout implementation — 2026-09-09

Bobby authorized the organization pass before a deeper content review. The
root `library/` has been removed. The requirements draft is now
`demo-build/02-spec/requirements.md`; optional authoring aids are in
`demo-build/library/`; the former healthcare guidance and tool patterns are in
`demo-build/demo-examples/cymbal-health/authoring/`. Runnable packages have not
moved. Behavior notes are in `docs/reference/companion-behavior/`. The retired
interview, brief, highlights, permissive-intake and proposed simulation material
has been removed from the tree; git keeps it.

Navigation, example path references and authoring entrypoints were updated.
The active presenter/conversation templates use requirement references. The
example's mandatory opening/closing claims and unsupported trigger guidance
were corrected; detailed example content remains for the next review.

Replay admission moved to `middleware/replay/recording-shapes/`. Relay loading,
CLI examples, Playwright launch configurations, wheel packaging and vendor
projection now use that source location. Installed Replay package paths and
consumer manifest keys remain stable; the vendor tool resolves older archives
using their original layout. No downstream consumer was updated.

Verification on the local candidate:

- `make check`: passed, including 144 Replay tests, 28 vendor tests, 1,055 relay
  tests, 53 sync tests, 132 client tests, 435 frontend tests, static checks and
  the hermetic headless delivery smoke.
- `make replay-dist-check`: passed; the built wheel served the baseline demo
  outside the checkout with 13 events and seven checkpoints.
- All ten catalog/provenance JSON and evidence snapshot files are byte-identical
  to their pre-move versions. Catalog documentation links were rebased.
- Local navigation links in the new authoring structure, behavior references,
  root/source indexes and catalog documentation resolve. Old source-path prose
  remains in explicitly historical records and pinned evidence.
- `git diff --check`: passed. No deployment or provider behavior was changed.

The changes remain uncommitted. The broader example/content consolidation is
intentionally deferred to the user's next content review.

## Deployment folder review — 2026-09-09

Scope: source and local generated-file inventory in this Console checkout only.
Observed HEAD: `4e541c66edc94f88d8f1342bce608d5726b5cea3`, with the ongoing
uncommitted navigation changes. No other repository, credentials, live resource
or deployment was inspected or changed. The folder remains unmoved.

### What is actually present

`deployment/` has nine tracked files, totaling 59,899 bytes, and seven ignored
Python bytecode files totaling 187,711 bytes. There are no checked-in built
bundles, container images, vendored dependencies or infrastructure definitions
in this folder. The three `__pycache__` directories are disposable local output
and will return when Python imports/tests run.

| Material | Role and evidence | Proposed disposition |
|---|---|---|
| `companion/sync.py` | Shared live authoring tool: validates portable configuration, plans a narrow provider update, requires exact target/digest confirmation, checks preflight/PATCH/readback, and stages pulls before overwrite. Used by authoring documentation and checked by Makefile. **TRACED**, source. | Keep under `scripts/companion/`, with its sync tests. It supports build/review iteration as well as publishing; it is not generated output. |
| `companion/tests/test_sync.py` | Tests schema rejection, target checks, bounded requests, redaction, readback mismatch and staged writes. Imported through `deployment.companion.sync` today. **TRACED**, source. | Move with the sync tool and update imports/Makefile rather than delete. |
| `companion/tests/test_push.py` | Tests `packages/cymbal-health/tools-app/push.py`, which was moved out of deployment earlier. Exercises endpoint/app guards, operation order and cleanup on failure. **TRACED**, source. | Colocate with the tools-app when the example package moves, or with a shared tool if that implementation is later extracted. Preserve coverage in the Makefile gate. |
| `cloud-run/README.md` | Settings reference for the live paired leave-behind: memory/Firestore profiles, admission and runtime configuration. Explicitly does not establish a deployed service. CI runs checks/build, not a deployment. **TRACED**, source/intent; actual hosted state **UNVERIFIED**. | Move shared settings to `docs/guides/deployment.md`; link from the final demo deployment stage. It is neither a build output nor a working Cloud Run deployment pipeline. |
| Three `__init__.py` files and `companion/.gitignore` | Python import support and staged-pull ignore rule. **TRACED**, source. | Carry necessary package markers to the selected tool/test layout; fix the ignore rule to cover the actual staged-output location. |
| Three `__pycache__/` directories, seven `.pyc` files | Ignored generated Python bytecode. **TRACED**, local state. | Safe to remove during the move; keep ignored, recognizing tests regenerate them. |

### Navigation corrections

- The Companion README invokes `uv run --project backend`; the supported
  environment is `middleware/relay`. It also leaves the actual source file
  location implicit: `sync.py` defaults to the Cymbal Health package YAML.
  A new-demo command should name its source file explicitly.
- The staged-output ignore rule is left in `deployment/companion/.gitignore`,
  while default pull output is now
  `packages/cymbal-health/.companion-agent.yaml.staged`. `git check-ignore`
  matches the old location but not the default current location. Move the
  protection to an appropriate shared ignore rule when reorganizing.
- Existing active references still name the removed
  `deployment/companion/tools-app-2/` directory. Update them to the actual
  package; preserve explicitly historical provenance and saved evidence.

### Recommended lifecycle and boundary

Add `demo-build/05-deploy/` after `04-review/` for this demo's publishing steps,
reviewed build reference, target/launch instructions and post-deploy smoke.
It should be a small operator entry point, not a duplicate of shared tools or
platform settings. Live resources may need configuration during `03-build/`
to make a real `04-review/` possible; final publication follows review.

After shared sync tooling and platform settings move to their proper homes,
the root `deployment/` directory can disappear. Update Makefile, test imports,
repository required-file checks, instructions and documentation together.
Run the existing sync/push tests and repository checks for that change; no
provider mutation or actual deployment is needed to verify the folder move.
Deep review or replacement of the provider tooling is outside this layout pass.

## Deployment layout implementation — 2026-09-09

Bobby approved the move, then clarified that the real Companion configuration
script belongs with its build rather than in `scripts/`. This supersedes the
proposed `scripts/companion/` destination above. Final locations:

- `demo-build/03-build/live-companion/`: configuration sync CLI, its instructions
  and sync tests. Its default example source and provider behavior are unchanged.
- `demo-build/03-build/companion-replay/`: renamed Replay build folder.
- `packages/cymbal-health/tools-app/tests/test_push.py`: tests beside their
  existing tool implementation, ready for the later example migration.
- `docs/guides/deployment.md`: shared live deployment settings.
- `demo-build/05-deploy/`: publishing/launch instructions after review.

The root `deployment/` and temporary `scripts/companion/` locations are removed.
Only generated Python caches and obsolete package/ignore scaffolding were
removed; sync and push test coverage remains in the Makefile gate. Navigation,
CLI examples, test imports/source resolution and repository-required paths
were updated. A root staged-output ignore rule now covers both example and
new live-build source locations. Historical records and pinned evidence retain
their source-era paths.

Focused verification passed: 53 sync/push tests, lint, type checking, repository
checks, CLI `--help`, local navigation links and both staged-output ignore
paths. No provider calls, deployment operations or other repository changes
were performed. The work remains uncommitted.

The integrated `make check` also passed after the final relocation, including
all 53 relocated sync/push tests and the hermetic headless delivery smoke.

## Live Companion build completeness review — 2026-09-09

The folder relocation organized existing files but did not create a complete
new-demo authoring workflow. This review inspected Console source plus the
installed `aa-companion` CLI and provisioning skill; no other demo/customer
repository or live resource was inspected.

| Needed capability | Existing owner / finding |
|---|---|
| Starter YAML | No neutral scaffold in `03-build/live-companion/`. The actual configured example is `packages/cymbal-health/companion-agent.yaml`; optional guidance examples are under `demo-build/demo-examples/cymbal-health/authoring/guidance/`. |
| Initial scaffold procedure | The current README starts with an already-authored YAML. No scaffold command or complete new-demo recipe was found in the inspected build/tooling paths. |
| Full configuration definition | `CompanionSource` supports guidance, display fields and one customer-message skill. Its provider model rejects unknown bindings. It is not a complete tools/knowledge/profile definition. |
| Create and attach | Local `sync.py` has only pull/push for an existing resource. The installed `aa-companion` CLI implements create, attach, per-concern push and backups; create reads `meta.json` and concern JSON files, not the local YAML format. A new scaffold must make that authoring-format boundary explicit. |
| Tool authoring and push | CES toolset source, `push.py` and `verify.py` live under `packages/cymbal-health/tools-app/`; their schemas call shared relay routes. These are a domain example to adapt, not an automatically generic starter. |
| Knowledge and resource setup | Provisioning instructions exist in the installed `aa-engineering` skill (`capabilities/`, `references/resource-contracts.md`). The tools-app README explicitly says its example has no knowledge/data-store use case. The dated `docs/guides/aa-companion-profile-runner.md` describes another configuration's observations; it is not a current reusable provisioning recipe. |
| Version history | Real Git history exists for the example YAML: `f727a64` initial package build, `c2a7093` first UAT revision, `78d59c5` later UAT revisions. No new-demo version index or snapshot workflow was found. `schemaVersion` versions the format; it does not identify a reviewed demo revision. |
| Existing planning | `.adlc/roadmap/versioned-companion-agent-yaml.md` already raised versioned configuration and shipped-experience alignment. `.adlc/spec/aa-companion-canonical-home.md` is about shared runtime ownership, not YAML scaffolding. Neither replaces the missing authoring recipe. |

Proposed complete working area: a build README; `templates/` with a neutral YAML
starter; the active `companion-agent.yaml`; `scripts/` for local scaffold,
validation and adapters to existing create/push/attach tools; `tools-app/` when
needed; `knowledge/` for prepared knowledge configuration/source references;
`environments/` for tracked placeholders and ignored real bindings; and a
`versions.md` index of named reviewed revisions and their Git commits. Keep
existing sync tests with the tooling. Retain one active configuration rather
than creating a pile of conflicting v1/v2/v3 files. The YAML-to-full-resource
contract must be reconciled before claiming a one-command complete build.

The next authoring pass should connect scaffold → requirements/design mapping →
local validation → required dependencies → create/update → attachment → readback
and cockpit review → named version. Reuse the existing CLIs and verification
code rather than building another independent provider client. These are
findings and a proposed structure, not completed new build functionality.

## Configure and push structure — 2026-09-09

Bobby selected two stages inside the live build: `configure/` owns the version
and its ingredients; `push/` includes cloud verification. This replaces the
previous proposal for a separate verify directory and the flat live-build tool.

`configure/versions/companion-agent-v1.yaml` is now a neutral, schema-valid draft
with explicit placeholders. The version index identifies it as unconfigured
and uncommitted; no previous customer versions or cloud completion are implied.
Sibling `guidance/`, `tools-app/`, `knowledge/` and `environments/` directories
have focused instructions and links to existing owners. Knowledge is for
authored demo articles; original material stays in intake. The existing Cymbal
tools app remains an example rather than being copied into a generic build.

`push/scripts/sync.py` and `push/tests/` replace the previous flat locations.
The default YAML is the local v1 starter; later versions must be selected with
`--file`. The Makefile and source resolution follow the new layout. The push
README keeps cloud readback with writes and routes creation/attachment to the
existing installed CLI. It explicitly distinguishes that CLI's JSON concerns
from the narrow guidance YAML; no new full provisioning implementation or
YAML-to-resource converter is claimed.

Verification: all 53 sync/push tests, lint, type checking, repository checks,
32-document navigation check, staged/real-binding ignores and portable-file
exceptions passed. The actual CLI produced a cloud-free plan from its new
default starter. `git diff --check` passed. No cloud writes or changes to
Ascension/other repositories were made. Changes remain uncommitted.

## Configure content and mirrored example — 2026-09-09

Bobby clarified that populated sample content belongs in singular
`demo-build/demo-example/`, with the same `01-intake` through `05-deploy` stages.
The main numbered folders are the clean customer workspace. This supersedes
the preceding placement of sample inputs and scripts in the main `03-build/`.
The existing healthcare authoring references moved to the example's `library/`.

The example now contains:

- A neutral v1 YAML starter and version index, plus an optional guidance entry.
- A fictional support-preparation KB article and reusable article template.
  Article content, guidance triggers, and tool implementation have distinct roles;
  a local KB file is not automatically imported or bound to the live Companion.
- A minimal CES tools app exposing the existing conversation-mapping endpoint.
  Its schema and auth shape derive from the existing Cymbal app; no new backend
  route or business behavior was invented. The full healthcare app remains in
  `packages/cymbal-health/` pending the runnable-package reorganization.
- A real environment-file example consumed by the tools push script: `app` and
  `server_url`. Runtime configuration remains with its existing owner.

The old package-local tools push/readback scripts and tests moved to the example
push area as one reusable implementation. Toolset URL rendering now discovers
OpenAPI toolsets from the selected app instead of hard-coding Cymbal names.
Readback receives the selected source directory explicitly. Existing generated
`environment.json` files are preserved and cause refusal, while the command
cleans up its own render after success/failure. The tests now use isolated
synthetic environment files rather than a developer's ignored `dev.json`.
The verifier's documented scope is tool/toolset/operation presence and app
display name; it does not certify complete field equality or business execution.
The package README's obsolete permissive-ID claim was corrected.

New regression checks failed against the old delivery implementation and pass
with the portable one. Focused verification passed: 58 sync/push/readback tests,
lint/type checks, repository checks, sample `cxas lint`, Markdown navigation,
cloud-free guidance planning and expected refusal of the example endpoint before
any provider command. The main `03-build/` contains only README/placeholders.
Makefile validates a populated customer build when present, otherwise the
reference example. No customer workspace was populated, no cloud resources were
changed, and Ascension/other repositories remain untouched.

Remaining consolidation is explicit: the existing runnable packages and saved
runtime evidence have not been duplicated into the example. The Replay example
stage links their current owners. Full YAML-to-resource provisioning and live
acceptance of the new neutral sample are not implemented/claimed by this pass.

Final integrated `make check` passed on this layout, including all 58 delivery
checks and the hermetic headless smoke. Sample `cxas lint` and the 42-document
navigation check also passed. Changes remain uncommitted.


### Correction: preserve the customer build scaffold (2026-09-09)

The example separation removed too much from the main live Companion workspace.
Restored its version YAML, guidance and article templates, empty article directory,
neutral tools-app starter, environment example, and shared push repo-tooling/distribution/tests.
Populated support guidance and the fictional KB article remain in demo-example.
Examples select their inputs explicitly through the main workspace's tooling;
Makefile checks the main scaffold directly. AGENTS.md and the repository check
now preserve this boundary. This supersedes the earlier instruction to copy the
scaffold out of demo-example when customer work starts.

Correction verification: repository checks, Ruff, Mypy, all 58 push/sync/readback
tests, local CES tools-app lint and links across 49 Markdown files passed.
No cloud operations were performed.


### Reusable assets and workflow migration (2026-09-09)

Replaced demo-build/library with reusable-assets/instructions, guidance and tools.
These optional collections are scaffolded for reviewed patterns; no healthcare
behavior was promoted to a generic default. The retained healthcare examples
moved to demo-example/reusable-assets/cymbal-health, with the redundant authoring
level removed. Their content review remains separate from this layout change.

Folded the facts/source note into 02-spec/README.md, the live and Replay link
pages into their build READMEs, and moved presenter/conversation templates to
04-review. The complete live Companion configure/push scaffold remains intact.
Updated navigation and the vendor resolver; the stable library manifest key
supports reusable-assets and both prior layouts without changing consumers.

Verification: 29 vendor tests, 58 Companion tooling tests, repository checks,
Companion Ruff/Mypy checks and local links in 51 Markdown files passed. The
scaffold skill's read-only Tier 2 audit noted a missing docs/decisions directory;
that unrelated directory was not added in this customer workflow cleanup.
No cloud operations or changes to other repositories were performed.


### Current-build migration (2026-09-09)

The console now loads demo-build/03-build/{front-end,live-companion,companion-replay}.
Root packages and customer-package selection are removed. CONSOLE_BUILD_DIR
(and Make BUILD_DIR) selects an explicit build directory for example rehearsal;
normal launches use the neutral scaffold without falling back to examples.
Cymbal Health is the worked example. Coverage/compatibility stories live in
middleware/replay/tests/fixtures. Shared push tooling remains in the main build.

The browser descriptor is /api/v1/demo. Vite serves/copies only recording JSON
under /demo-recordings, and proxies composed Replay to the same relay. New builds
may omit a guided recording and use empty business-tool catalogs. Invalid selected
recordings and malformed inputs still refuse startup. Legacy recording wire fields
and admitted capture/catalog bytes are preserved.

Verification: make ci passed (/tmp/aa-final-ci-recheck.log); neutral and example
browser checks passed (/tmp/aa-final-browser.log); isolated Replay install and
HTTP/static checks passed (/tmp/aa-final-replay-dist.log); the example tools app
passed local cxas lint. The example production recording matches its source,
and the neutral production output contains no Cymbal recording. The first CI run
hit an unchanged microphone test timeout; its focused 20-test suite and subsequent
full CI run passed. No cloud resources or other repositories were modified.

### Root support folders (2026-09-09)

Moved root script utilities into repo-tooling/checks and repo-tooling/distribution, with
Makefile callers, root resolution and archive lookup updated. Exporting older
committed source still resolves its original scripts layout. This work does not
complete or resume the provisional Ascension Replay consolidation.

The root node_modules contained only a Vitest cache and was removed. The runner
folder contained documentation and an empty scenario directory; its usage now
lives in demo-build/04-review/live-companion.md and points to the existing
middleware implementation. The hosted command uses the current module path.
Google module references moved to docs/reference/google-ui-modules. Reactive
probe code and data moved intact to docs/research/reactive-companion, with an
archived-research introduction. Current links and code reference paths were
updated; pinned recording-shape evidence bytes were not rewritten.

Repository checks, 29 distribution tests, scenario validation and the API-only
Companion smoke passed. Moved-reference links resolve and research probe/data
bytes match the pre-move snapshot. Ascension and cloud resources were untouched.
