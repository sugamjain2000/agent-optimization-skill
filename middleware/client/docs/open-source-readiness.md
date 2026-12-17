# Open-source readiness

**Goal: open-source READY — not open-sourced.** The kit is NOT being
released; there is no plan to publish it. "Ready" is the quality bar: the
package is held to the standard of a public headless SDK — *"grab this
repo if you want a headless, typed client for the CES Companion API"* —
so that every doc is true, every example runs, and the code is gorgeous,
professional work. Readiness is a forcing function for quality, and it
keeps the release option open without exercising it. The console-side
agent owns enforcing this document; every kit change is reviewed against
it from now on.

Release ceremony (licenses, npm publishing, CHANGELOG, repo extraction)
is explicitly **out of scope** — the kit stays private and
`"license": "UNLICENSED"` stays. This document is only about the code
holding the standard.

## Gate 1 — Truthfulness (the lesson of the first review)

- No aspirational docs: every documented behavior has the code and the
  test behind it. No "gotchas" for fixes that don't exist, no mock data
  presented as live, no hardcoded personas in library code.
- README claims are verified from a clean clone: the quickstart runs, the
  example count is right, the hook list matches the exports.
- Docs, types, and tests agree on every enum and shape.

## Gate 2 — Code quality bar

- TSDoc on the entire public API; generated API docs build clean.
- Tests: vitest 4.x (G9-R1), typechecked, covering the public surface —
  delivery semantics, A1 mapping, DLP boundaries, adapter compatibility
  against the pinned assistant-ui version.
- Zero `as any` in `src/` (one known instance: `reducer.ts:519` — the
  wire type should declare `parameterSummary`).
- Build: ESM + `.d.ts`, `sideEffects: false`, tree-shakeable subpath
  exports (`/core`, `/react`, `/assistant-ui`), Node 24 toolchain.
- Examples ship only if they run from a clean clone with documented
  steps; anything aspirational is deleted, not kept as decoration.

## Gate 3 — Repeatable verification

- One gate runs everything: typecheck (tests included), vitest, build,
  and the public-registry lockfile check — green before every push.
- The wire contract (`companion_event_v1`) is documented as the
  package's primary artifact, versioned, with a compatibility policy.

## Gate 4 — Generic by construction

A public headless kit carries **no consumer-specific surface**. Host
applications extend via namespaced event kinds (see ledger entry G10)
and slot their own UI on top; the kit never grows console-only concepts.
The demo console is the reference consumer, not a special case.
