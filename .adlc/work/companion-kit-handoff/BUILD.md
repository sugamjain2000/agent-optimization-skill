# Companion Kit handoff — October 19, 2026

Bobby selected implementation of the cross-repository handoff, then REA setup
and the v1.0/v1.1 native coaching investigation. GECX owns the
[distribution agreement](https://github.com/cloud-gtm/gecx-demo-console/blob/main/.adlc/spec/companion-kit-distribution.md).
AA's [consumer guide](../../../docs/guides/consumers.md) owns its local commands;
`companion-kit.toml` records the selected source revision.

The `0.2.0` source export preserves AA's explicit SSE and `./replay` interfaces,
brings in GECX's workflow/theme work, and retains reset and approval safeguards.
AA owns its gateway, application, Replay service, and golden recordings.
Reusable Kit edits belong in GECX. AA's gateway-schema and golden-recording
checks moved to `frontend/src/kit-consumer/`.

## Validation

- Kit: 251 cases pass; frontend: 539 cases, lint, strict types, and knip pass.
  The frontend count includes 45 gateway-schema/recording/replay cases.
- Distribution: 41 cases pass, including older AA pin compatibility and GECX
  source provenance. The offline receipt and full local-source checks pass.
- The repository gate and five hygiene checks pass after the upstream fixture
  project names were made explicitly fictional and exported file endings were
  normalized. The first gateway sweep passed 1,205 cases; its one hygiene
  failure is corrected and its five-case suite passes.
- `npm --prefix frontend run build:replay` and `uv run verify/replay_uim.py`
  pass. The actual AA Replay host renders Google's native module, delivers its
  authored guidance/tools and private inquiry, and rewinds/restarts through the
  local runtime. Results remain under ignored `verify/results/replay_uim/`.
- The final locked CI gate follows the consumer commit, so export tests also
  exercise the committed new package. No deployment, real provider generation,
  business action, or phone call was performed.
- The first locked gate passed all 1,206 gateway cases, 251 Kit cases, and
  distribution/Replay checks. Two frontend timing failures remained under
  concurrent load. The summary-authority case now waits for its asynchronous
  token binding, and frontend Vitest uses four workers. Both affected suites
  pass all 33 cases; the locked gate is being repeated with two Make jobs.

## Continuation

The final `make ci J=2` passed: repository checks, 41 distribution cases,
539 frontend cases with lint/types/knip, 251 Kit cases, 1,206 gateway cases,
178 Replay cases, locked installs, and the production build. The source pin is
in `companion-kit.toml`; accepted implementation commits are `8908588` and
`ecfe2af`. Browser evidence above remains applicable: the follow-up changes
only awaited test state and worker count.

The GECX work record owns the pinned REA installation and coaching comparison.
Local acceptance is complete; publishing and merge state remain separate from
that result.

The subsequent REA preflight repaired the GECX asset observer to watch the
loader's exact version pair and restored the earlier loader retry/order
regressions. AA now consumes that source revision through its receipt, with
76 managed files. Runtime URLs remain Common v1.17 and Companion v1.0. The
affected repository/Kit/frontend/distribution CI lanes pass for this final
refresh: 257 Kit cases, 539 frontend cases, 41 distribution cases, the source
receipt, strict types/lint/knip, locked installs, and production build. The
fresh production Replay build, actual native-module browser run, and full
local-source pin comparison also pass. Gateway and Replay service code are
unchanged from their full CI acceptance above.

Bobby selected keeping the commits local on October 19, 2026. The handoff is
complete on the local branch; no push, PR, merge, or deployment is selected.
