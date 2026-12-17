# Companion source consolidation

Assessed 2026-09-07 under Bobby’s request to audit both repositories, recover
completed work and consolidate duplicate sources. This is an as-built findings
record, not another requirements register or build queue. Start with the
[master source map](../../docs/README.md).

## Scope and evidence boundary

The inventory covered Git-tracked and nonignored untracked regular files in
`agent-assist-demo-console` and `gecx-executive-demo`, including hidden `.adlc/`
and `.agents/` files. Content review focused on Companion contracts, Replay,
Google module research, evidence, vendor boundaries, EXEC context capture and
their documentation. Unrelated CXAS and Insights internals were inventoried,
not exhaustively reviewed. Exact file hashes found byte-identical copies;
import searches and source tracing determined whether apparent duplicates had
independent owners or runtime callers.

Console began at `b828f76568eaadb483c590fb5a55f2cc16279e8c` on
`integration/full-agent-assist-port`; EXEC began at
`acf576709b757d3f4d63a67b87fa2afef6fde4d3` on `click-thru-steps`.
Expanded Replay changes were uncommitted at audit start. Neither a historical
pin nor an earlier build proves subsequent source changes.

| Plane | What was inspected | Limit |
|---|---|---|
| Intent | User decisions, both AGENTS files, requirements, roadmap/spec/run records | Old plans are not current acceptance authority |
| Source | Inventory/hashes, active imports, compiler/service/client/hosts, DTO generation and vendor tooling | Focused contract and ownership audit, not a line-by-line review of every file |
| Runtime | Local CI, isolated Replay service and actual Google component browser acceptance | Test processes only; no production/deployment equivalence claim |
| State | Selected authored packs, exact captures, pinned snapshots, local receipt implementation and tests | No production customer data or deployed durable stores inspected |
| External | Saved provider observations, shipped Google module contract research and current browser asset hashes | No new live provider call, Google resource write, deployment or customer transport rehearsal |

Final tested source: Console `45fd736b6b1f77e2c71e299245293c4d2c94bec0` and EXEC
`b90822badd2a9d1d3c4e75d16fae2fd7d9bfbd57`. Both full CI gates pass; current
Replay additionally passes isolated wheels, actual-module browser acceptance
and fresh committed-archive consumer installation. The later evidence-only
commit changes no runtime source or accepted artifact.

## Ownership after consolidation

| Subject | One master | Consumer or retained material |
|---|---|---|
| Replay compiler, service and authoring validation | Console `middleware/replay/` | EXEC’s unused prototype and duplicate test removed |
| Canonical events and playback semantics | Console `middleware/client/`, canonical Python event/recording models | Generated schemas/DTO projections and commit-pinned vendor copies |
| Shared cockpit and React/Google module Replay hosts | Console `frontend/` and `repo-tooling/distribution/replay-hosts-files.json` | EXEC’s running legacy cockpit remains until consumer adoption |
| Shape contracts and provenance | Console `docs/reference/google-ui-modules/`, owning provider/Kit registers and `library/recording-shapes/` | Exact historical snapshots and captures retain their evidence identity |
| Replay acceptance | Console `docs/requirements/companion-replay.md` | EXEC adoption run links to its EXEC column |
| Full live runtime acceptance | Console provider, relay and frontend registers | Separate from Replay completion |
| Customer story, transport, context receipt, journey and Insights | EXEC `demo-packages/`, gateway integration and host/service code | Shared Replay accepts a context slot; it owns no customer session |
| Brand primitives | Existing design-system source and generated artifacts | Intentional local primitives remain as required by EXEC AGENTS |

## Findings and disposition

`TRACED` means the named source or proof supports the claim. `SUSPECT` means
source indicates a possible defect without its consequential live path proved.
`UNVERIFIED` names a plane not inspected. `EXPECTED-FAIL` is a deliberate reject
or unsupported path. Each remaining item routes to an existing owner.

| Claim / plane | Evidence and state | Consequence and disposition | Confidence / next probe / owner |
|---|---|---|---|
| Vendor tests compared archived content to an uncommitted working file. Source/test. | Two library sync tests failed after the README edit although sync correctly used Git archive. **TRACED**. | Assertions now read the manifest-pinned Git blob; dirty source no longer causes false drift failures. | High. The failing-then-passing vendor suite validates the archive boundary. |
| Two Replay compilers existed, but EXEC’s prototype had no runtime callers. Source. | `apps/demo-api/src/storyboards/` and its one test; repository import search. **TRACED**. | Removed five prototype files and duplicate test (1,597 lines). Sibling catalog dependency also removed. EXEC `make ci` passes. | High. Future compiler work goes to Console; adoption remains in the EXEC Replay run. |
| Existing module knowledge was omitted from the earlier Replay investigation. Intent/source. | 15 `docs/reference/google-ui-modules/` files, 32 pinned entries in `source-index.json`, Q14/A6 answers, relay E2-r/G4-r and provider rows. **TRACED**. | Master map now exposes all sources. Captures, source contracts and render observations have distinct provenance. Missing full canonical captures no longer masquerade as unknown capabilities. | High. Admission catalog and Replay EARS register own further expansion. |
| Some current documentation contradicted established module support. Source. | Stale “no failed-tool wire state,” “no module workflow,” and noncanonical wire examples versus Q14, machine-derived fields and actual adapter. **TRACED**. | Corrected UIM index/payload guide, event/wire references and workflow descriptions. Exact pinned evidence snapshots remain unchanged. | High. Later source/render corrections must update the reference owner, not the snapshots. |
| Requirement totals and work states were duplicated and inconsistent. Intent. | Register headers disagreed on row counts; old split README proposed work already done; active runs pointed to old candidates. **TRACED**. | Removed copied totals and stale migration instructions. Kept rows in separate owning registers; plans now link to them. Corrected run/index links and superseded EXEC authoring state. | High. Read row evidence for completion; no new status queue. |
| EXEC handoff documentation claimed a real agent-side conversation. Intent/source. | `services/agent_assist_service.py::handoff` calls `CxasReceiptStore.freeze`; no provider creation there. **TRACED**. | Updated architecture, package guide, authoring skill and readmes to describe local context capture followed by scripted playback. CES and Dialogflow remain customer transport choices. | High. Real transport/modality rehearsal stays in Replay’s deferred EXEC capture rows. |
| EXEC startup log still infers live Agent Assist from a customer Dialogflow profile. Source. | `apps/demo-api/src/main.py::lifespan` logs `agent_assist=live` when profile exists. **TRACED**. | The label overstates runtime behavior; runtime change is retained for the existing consumer integration work. | High. Correct and test under Replay `customer-api-binding`; no provider probe needed to fix the log. |
| Two live normalizer implementations handle article fields differently. Source. | `provider_events/normalizer.py::_knowledge_sources` reads title/displayTitle; `provider/normalizer.py` also reads `knowledgeArticleTitle/Url`. **SUSPECT** consequential loss. | A real payload reaching the first path may lose article metadata. Replay’s authored projection does not depend on this live normalization path. | Medium. Reproduce with source-confirmed payload through the actual live route before fixing; owning provider/frontend grounding requirements remain separate. |
| Reactive tool fields decode but do not mount an answer-associated tool in the current Replay Google module path. Runtime/source. | Current bundle trace and the 15-beat actual-component acceptance; details in `docs/reference/google-ui-modules/tools.md`. **TRACED** for bounded ANALYZE_CONTENT path. | Keep canonical association; use a labeled host reactive-tool supplement. Do not inject a false proactive tool merely to force rendering. | High for tested path; no claim about all connector/streaming paths. Replay module-supplement row owns acceptance. |
| A confirmed tool embedded in an initial reactive answer can leave stale embedded state after later completion. Source. | New failing-then-passing compiler regression. **EXPECTED-FAIL** after guard. | Compiler now rejects this attachment before readiness. Readonly reactive tools and guidance-bound recorded confirmation remain supported. | High. Supporting reactive confirmation requires a separately verified lifecycle reconciliation; no fictional outcome is admitted. |
| Old Kit/player copies are still used by EXEC. Source. | EXEC feature imports, local `packages/companion-kit`, server player/emitter and no Replay vendor pin. **TRACED**. | Keep until shared-player adoption proves replacement; deleting them now would break the running demo. | High. Existing Replay legacy-removal and detached-consumer rows define the deletion gate. |
| Deployed runtime/configuration matches these checkouts. External/runtime/state. | No deployment or production state inspection in this audit. **UNVERIFIED**. | Local CI and Google component tests cannot establish current deployed state or fresh provider behavior. | No claim. Use existing live release and EXEC transport acceptance gates when that work is authorized. |

## Intentional copies retained

- EXEC portal and cockpit `base-ui` trees are deliberately separate under its
  AGENTS instructions. Four matching primitives/hooks are not competing masters.
- The matching transcript `TurnTail` remains part of each active cockpit until
  EXEC adopts the shared host. Consolidating it alone would add a temporary seam.
- Python DTO projections, TypeScript recording schema and source-owned vendor
  copies are reproducible outputs. Their source/pin is authoritative.
- Contract evidence snapshots are immutable copies of historical Git sources.
  Editing them to match newer documentation would destroy their evidence pin.
- `vendor/cxas` has a separate upstream and lifecycle from Companion Replay.
  Generated design tokens retain their own source ownership.
- Four EXEC Replay specs, completed runs and previous browser/build records
  retain design or verification provenance. Index banners distinguish them
  from current requirements; no mass archive move or content deletion was needed.

## Remaining work

The [Console Replay run](../work/companion-replay/BUILD.md) owns current completion;
[EXEC adoption](../../../gecx-executive-demo/.adlc/work/companion-replay/RUN.md)
remains deferred. Current evidence and human review limits are in the Replay
register. Live normalizer/provider behavior remains in the live registers.
This audit creates no parallel task ledger and does not certify deployment.
