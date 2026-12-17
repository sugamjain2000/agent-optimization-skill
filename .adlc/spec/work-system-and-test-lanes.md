# Work-system and test lane alignment

**Status:** complete · **Owner:** Bobby · **From:** [verification migration](../roadmap/verification-migration.md)

---

## Definition of done

- **Kind of work:** `.adlc/` work-system artifacts, `Makefile` / `repo-tooling/checks/` diff-scoped lane routing, and removal of brittle source-string and git-history unit tests from `tests/`
- **Moves:** "Diff-scoped `make check` and full `make ci` pass with zero brittle AST/source-string or git-subprocess tests in `tests/`" in [deliverable/scope.md](../deliverable/scope.md#done)
- **Checks:** `make check` (`_repo`, `_gateway`, `_replay`, `_kit`, `_frontend`). Runtime stage: none
- **Proof types the rows may claim:** Code
- **Not verified here:** Live Cloud Run or live Dialogflow/CES API calls (isolated in `verify/`)
- **Verify scripts:** `verify/replay_uim.py`, `verify/surface_permutations.py`, `verify/verify_localhost_console.py` (routed to `repo` lane on edit without running browser harnesses during `make check`)

---

## Summary

Reconciles `agent-assist-demo-console`'s `.adlc/` folder (`deliverable/scope.md`, `deliverable/requirements.md`, `deliverable/design.md`, `deliverable/testing.md`, `roadmap/ROADMAP.md`, `spec/README.md`, `findings.md`, and `process-feedback.md`) and test lanes to the current `loso-builds` work system. Diff-scoped `make check` selects only touched lanes (`repo`, `gateway`, `replay`, `kit`, `frontend`, `distribution`), `verify/*` edits route to `repo` instead of triggering `LANES=all`, `middleware/gateway` scopes pytest collection to `tests/` so distribution packaging tests are not run twice, and source-file regex / `git show` subprocess assertions are replaced by `repo-tooling/checks/check-repository.sh` static boundary checks and offline SHA-256 contract digest verification.

**Why now:** Fast, deterministic, diff-scoped lanes keep iteration tight while static import-boundary checks belong in `check-repository.sh` rather than brittle unit tests.

---

## Assumptions

1. **Diff-scoped lane router (`repo-tooling/checks/lanes.sh`)** — `git status --porcelain` and `git diff --name-only` against `BASE_REF` identify all modified files in a working tree or branch.
2. **Recorded contract SHA-256 digests (`middleware/replay/src/companion_replay/_contracts.json`)** — Each compiled contract snapshot already records its source file `sha256` digest in `_contracts.json`, so offline SHA-256 verification proves byte-for-byte immutability without invoking `git show <commit>:<path>`.

---

## Requirements

- `65-diff-scoped-lanes-and-verify-isolation` — [requirements › Work-system and test lane alignment](../deliverable/requirements.md#work-system-and-test-lane-alignment)
- `66-zero-source-mirror-or-git-subprocess-tests` — [requirements › Work-system and test lane alignment](../deliverable/requirements.md#work-system-and-test-lane-alignment)

### Not in this change

- **Customer tenant runtime or workflow normalization changes** — covered in [customer-tenant-provisioning-and-hygiene.md](customer-tenant-provisioning-and-hygiene.md) and [companion-workflows-and-uim-delivery.md](companion-workflows-and-uim-delivery.md).

---

## Architecture and data flow

### Components

```text
Makefile (make check)
  └── repo-tooling/checks/lanes.sh (diff-scoped lane selector)
        ├── docs/* | .adlc/* | .github/* | verify/*  ──► repo (check-repository.sh)
        ├── middleware/gateway/*                     ──► gateway (pytest tests/)
        ├── middleware/replay/*                      ──► replay (pytest tests/)
        ├── middleware/client/*                      ──► kit (vitest + tsc)
        ├── frontend/*                               ──► frontend (vitest + eslint + tsc + style-gate)
        └── repo-tooling/distribution/*              ──► distribution (pytest repo-tooling/distribution/tests)
```

### Boundary enforcement in `repo-tooling/checks/check-repository.sh`

Static architectural import and event boundaries previously checked via `Path.read_text()` or `fs.readFileSync()` inside unit test suites now execute in `repo-tooling/checks/check-repository.sh`:

1. `middleware/gateway/src/companion_gateway/provider_events/normalizer.py` must contain zero references to `companion_gateway.uim`.
2. `middleware/client/src/core/` must contain zero imports from `../uim` or `./uim`.
3. `middleware/client/src/uim/` must contain zero imports from `../core` or `./core` and must not fabricate `analyze-content-(requested|response-received)` DOM events.

### Offline contract snapshot verification in `middleware/replay/tests/test_contract_compilation.py`

`test_contract_snapshots_match_recorded_sha256` computes `hashlib.sha256(snapshot_path.read_bytes()).hexdigest()` for each pinned contract file (`companion_event_v1.schema.json`, `console_event_v1.schema.json`, `canonical-GuidanceCategory.json`) and asserts equality against the `sha256` recorded in `_contracts.json`, removing the `subprocess.run(["git", "show", ...])` dependency on git history depth.

---

## Invariants

1. **`make check` is never `LANES=all` by default** — Only explicitly unknown root-level build files may trigger all lanes; edits under `verify/*` map to `repo`.
2. **Offline `tests/` vs. on-demand `verify/`** — No test under `middleware/*/tests/` or `frontend/src/**/*.test.*` may start a browser, bind a network port, or shell out to `git` or `gcloud`.

---

## Verification

| Req | Design mapping | Check |
|---|---|---|
| `65-diff-scoped-lanes-and-verify-isolation` | `repo-tooling/checks/lanes.sh`, `middleware/gateway/pyproject.toml`, `.adlc/deliverable/{design,testing,scope,requirements}.md` | `make check LANES="repo gateway"` from repository root |
| `66-zero-source-mirror-or-git-subprocess-tests` | `repo-tooling/checks/check-repository.sh`, `middleware/gateway/tests/test_provider_event_normalizer_coalesce.py`, `middleware/client/tests/uim-connector.test.ts`, `middleware/replay/tests/test_contract_compilation.py` | `make check LANES="repo gateway replay kit"` from repository root |

Run before candidate review:

```bash
make check LANES="repo gateway replay kit frontend"
```

### Deviations

| Assumption or design point | What turned out true | What was done | Disposition |
|---|---|---|---|
| `middleware/gateway` pytest speed | `pytest` in `middleware/gateway` had no `testpaths` setting and walked up/across to collect `repo-tooling/distribution/tests/test_vendor.py`, adding 90s to `_gateway` | Added `testpaths = ["tests"]` in `middleware/gateway/pyproject.toml` so `_gateway` runs 1,163 tests in ~9s while `_distribution` owns `test_vendor.py` | accepted |
