# 05 · Middleware layout, naming, and requirement traceability

Status: moved 2026-09-06 (steps 1–2 done). Step 3 superseded 2026-09-06 by the three registers under `docs/requirements/` (owner clauses became separate gateway and frontend rows). Steps 4–5 open. This is the
"rename the middleware service" spec that did not exist anywhere in this
repository; the only ontology on record is `cxas-session`'s, and it covers
the CXAS pair, not this one.

## Why now, and why not yet

Three things surfaced during the spec-01 live gate that this spec answers:

- **The finish line was not written down for the middleware.** REQ-C6 was
  marked *Built* with green tests and failed on the first live click for
  three separate reasons (UIM-71), none of which any requirement named:
  which process emits the gate event, which process wires the button, what
  the CONFIRM body must carry. Each gap sat on a seam between the Python
  service, the TypeScript kit, and the React host, and the EARS matrix only
  said "the portal shall".
- **Naming.** `backend/` holds a Python package called `console`, distributed
  as `demo-console-backend`; `companion-kit/` is `@gecx/companion-kit`;
  `frontend/` is `demo-console-frontend`. Nothing in those names says which
  is the middleware and which is the consumer.
- **File size.** Thirteen source files are past 800 lines; the largest is
  1,974 (`backend/src/console/calls/repository.py`). `cxas-session` split its
  three long files as pure motion (its `split-large-files` report) and set
  the precedent this repo has not adopted.

The right moment is **after** spec-01's last two items (UIM-72 row
completion, B6 six-turn watch) and **before** spec-04's Cloud Run deploy,
because the deploy configuration bakes in paths and distribution names. Do
the move once, before anything external depends on the current tree.

## The shape: one middleware, two ends, one host

Mirror `cxas-session`: `gateway/` + `client/` are the middleware, both ends
carry one version, the host is a consumer.

```text
agent-assist-demo-console/
├── middleware/
│   ├── gateway/          Python  — today backend/src/console (+ tests)
│   └── client/           TypeScript — today companion-kit
├── frontend/             React hosts + cockpit; consumes middleware/client
├── deployment/           companion definition, Cloud Run, environments
├── docs/                 requirements, QA log, specs, contracts
├── scenario-runner/      API-only two-seat smoke
└── docs/reference/google-ui-modules/, vendor/  reference material (see "Prune" below)
```

### Names

The server is `gateway`, the same word the CX demo console uses, so the two
consoles read alike. Agent Assist used `relay` until 2026-09-14; Bobby dropped
it because it read too close to `replay`.

| | Today | Proposed |
|---|---|---|
| Python directory | `backend/src/console` | `middleware/gateway/companion_gateway` |
| Python distribution | `demo-console-backend` | `companion-gateway` |
| TypeScript directory | `companion-kit/` | `middleware/client/` |
| npm package | `@gecx/companion-kit` | `@gecx/companion-kit` |
| React entry point | `HeadlessCompanionClient` | unchanged; the import path is the namespace |
| host | `frontend/` (`demo-console-frontend`) | unchanged |
| wire contract | `companion_event_v1` | unchanged (`event-contract.md` is the contract) |

`aa-companion` is the product word already used by the CLI in loso-skills
and by `deployment/companion/`; `@gecx` says whose. Decision for Bobby: keep
`companion-kit` as the npm name (known to the protobuf agent) or rename with the move. The spec recommends renaming
with the move — one rename event, not two.

### What does not move

`frontend/src/hosts/*` and `frontend/src/cockpit/*` stay where they are.
`frontend/src/cockpit/assist/uim/bridge.ts` is host code (it adapts kit
state to Google's module) and stays in the host. `deployment/` stays.

### Prune (separate decision, same pass)

`spikes/`, `docs/reference/google-ui-modules/` and the extraction provenance now
consolidated in `docs/guides/consumers.md` are construction history. Per the "prune working
notes approaching prod" rule, decide each one: keep as reference or delete. Not part of the pure-motion commit.

## Requirement traceability: who shall

The EARS matrix keeps one row per requirement, but every row that crosses a
seam gets three clauses, each naming its owner, in this order:

```text
REQ-C6 · WHEN the agent confirms a NEEDS_CONFIRMATION tool card…
  frontend  shall render a gate card with an enabled Approve while the kit
            holds a PENDING gate for the call, and call the client's
            confirmGate(gateId) on Approve.
  client    shall POST /kit/gate {toolCallId, action, overrides}, mark the
            gate CONFIRMED optimistically, and roll back on a non-2xx.
  gateway   shall emit gate.pending for every NEEDS_CONFIRMATION execution,
            resolve toolCallId → provider answerRecord server-side, and
            submit suggestionInput {CONFIRM, answerRecord, parameters =
            stored inputParameters ⊕ overrides} on the HUMAN_AGENT participant.
  provider  (observed) executes the tool; publishes no COMPLETED result on
            the proactive path (UIM-72).
```

Rules:

- **Owner words are fixed:** `frontend`, `client`, `gateway`, `provider`. A
  clause with no owner is not a requirement.
- **"Built" requires every owner clause to have a test** in that owner's
  suite; **"Verified"** requires one live run that crossed every seam the
  row names. UIM-71 is the example of what "Built" without that meant.
- **The wire is a clause, not a footnote.** When a row changes what crosses
  `/api/v1/kit/*`, `/api/v1/companion-tools/*`, or `companion_event_v1`, the
  row cites the contract section it changes and `event-contract.md` changes
  in the same commit.
- **Definition of done for a spec** = every row it names is Verified, or is
  marked Blocked with the owner and the QA row that blocks it.

### Applying it to the existing matrix

`docs/requirements/register-history.md` is now past 950 lines and holds 78 rows after the
2026-09-05 review passes (which added group J and owner clauses on B6, C5,
E2, G4, G7). Rather than split the file yet, add the owner clauses to the
remaining seam-crossing rows (C, D, G, H) as a documentation pass after the
move, keeping the prose evidence blocks as they are; if it passes 1,200
lines, split by group. Groups A and B are provider observations
and stay as written.

## File size ceiling

**800 lines per source file; 1,200 per test module; generated files exempt**
(`frontend/src/api/schema.d.ts`, 6,012 lines, is generated from the OpenAPI
document). Enforce in `repo-tooling/checks/check-repository.sh` once the offenders below
are under the line, so the check never fails on day one.

Current offenders, largest first (non-test, non-generated):

| File | Lines | Split along |
|---|---|---|
| `backend/src/console/calls/repository.py` | 1,974 | lifecycle transitions / presence & offers / provider binding |
| `backend/src/console/provider_events/repository.py` | 1,445 | receipts / correlation / tool-gate records |
| `backend/src/console/kit/repository.py` | 1,441 | operations / feedback / gates / summary |
| `backend/src/console/media/service.py` | 1,319 | signalling / readiness / cleanup |
| `backend/src/console/calls/service.py` | 1,221 | by lifecycle verb |
| `backend/src/console/provider_events/normalizer.py` | 1,154 | tool executions / guidance / summary & replies / lifecycle |
| `backend/src/console/runtime/composition.py` | 1,058 | by subsystem factory |
| `backend/src/console/presenter/routes.py` | 1,035 | by route group |
| `backend/src/console/media/registry.py` | 998 | — |
| `backend/src/console/access/repository.py` | 965 | sessions / controller leases |
| `companion-kit/src/core/client.ts` | 943 | transport / actions / state |
| `backend/src/console/presenter/messages.py` | 848 | — |
| `backend/src/console/kit/service.py` | 824 | inquiry & summary / feedback / gate |

Method: `cxas-session`'s — one file per commit, pure motion, no behaviour or
wire change; for classes whose methods outnumber their natural top-level
seams, private mixins plus a `self`-typed host Protocol so each mixin
type-checks alone. Each split is a Sonnet-worker unit; the parent re-gates
(`make test`, `make repo-check`) and merges.

## Order of work

1. **Move** (one commit, pure motion): `git mv backend middleware/gateway`,
   `git mv companion-kit middleware/client`, rename the Python package and
   distribution, update `Makefile`, `pyproject.toml`, `package.json`
   workspaces, the Vite alias for `@gecx/…`, `repo-tooling/checks/check-repository.sh`,
   `deployment/cloud-run/*`, `.claude`/launch entries, and every doc path.
   Gate: `make test`, `make repo-check`, both dev servers boot, one live
   text call end to end.
2. **Rename decision** applied in the same commit or explicitly deferred in
   this file.
3. **Owner clauses** on the seam-crossing rows of `requirements.md`; the
   README of `docs/specs/` gains the "Built/Verified" definitions above.
4. **Splits**, one file per commit, largest first, until nothing tracked is
   over the ceiling; then the ceiling goes into `check-repository.sh`.
5. **Prune** decisions recorded and applied.

## Verified when

`tree -L 2` reads as the diagram above; `make test` and `make repo-check`
pass; a two-browser text call with one confirmed `order_new_card` works
from the moved tree; `check-repository.sh` fails on any tracked source file
over the ceiling and passes on the tree as committed; every row in groups
C, D, G, H of `requirements.md` carries owner clauses.
