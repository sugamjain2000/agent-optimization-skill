# Stricter frontend standards

**Status:** draft · **Scope:** approved · **Owner:** Bobby · **Roadmap:** [entry](../roadmap/voice-pilot-port-candidates.md)

---

## Definition of done

Frontend lint, frontend and Kit TypeScript configuration, and shared cockpit form/notice components. Every quoted acceptance condition has its named evidence.
Run `make check` and `make ci` on the implementation candidate. This spec
authorizes no deployment. Browser, listening, and live-provider checks are
on-demand evidence, not new repository gates; they cannot be claimed from
unit tests. Keep unmet acceptance conditions unverified.

**Proof types:** Code. Runtime stage: local candidate build; no cloud release.
Any listening or live-provider acceptance remains separate evidence.

---

## Summary

Make the existing frontend checks catch unsafe types, and finish the shared token-based form components used across cockpit and host surfaces without changing their behavior.

---

## Assumptions

1. `frontend/eslint.config.js` extends recommended TypeScript rules but does not explicitly declare both requested rules. Make their effective severity unambiguous.
2. `frontend/tsconfig.json` and `middleware/client/tsconfig.json` use strict mode but omit the two requested flags. Kit sources are also included through frontend path aliases.
3. The baseline currently provides buttons and several primitives; inputs, selects, and notices are not a complete shared set. Preserve the existing interactive behavior when replacing markup.

---

## Scope

### Req matrix

Quoted from [scope](../deliverable/scope.md); scope wins if they differ.

| Req | Type | Shall | Acceptance | Verified |
|---|---|---|---|---|
| `55-strict-lint-rules` | Code | The frontend lint configuration shall require type-only imports and reject explicit `any` | The lint lane in `make check` passes with both rules as errors | Verified 2026-09-16: `eslint.config.js` sets both rules to `error`; `npx eslint .` and the `make check`/`make ci` frontend lanes pass clean. |
| `56-strict-typescript-flags` | Code | The frontend and Kit type checks shall enable `exactOptionalPropertyTypes` and `noUncheckedIndexedAccess` | The type-check lanes in `make check` pass with both flags on | Verified 2026-09-16: both flags on in `frontend/tsconfig.json` and `middleware/client/tsconfig.json`; frontend `tsc --noEmit` and kit `npm run check` pass inside `make check`/`make ci`; wire-shape tests (recording-schema, canonical-reducer) green. |
| `57-shared-token-form-components` | Code | The cockpit shall render text inputs, selects, and status notices through shared token-based components | Ad hoc input, select, and notice markup in cockpit and hosts is replaced; the repository check finds no literal colors or pixel font sizes in them | Verified 2026-09-16: baseline `Input`/`Select`/`Textarea`/`StatusNotice` added under `baseline/components/ui/`; all ad hoc `input`/`select`/`textarea` markup outside the baseline migrated (assist view, workflow capture, feedback, turn composers, theme, Replay demo and presentation selectors, paired pickers); repo check passes with no literal colors or pixel font sizes. |

### Out of scope

The four `later` rows and deferred product/platform changes in scope remain
excluded. The voice pilot stays read-only.

---

## Architecture and data flow

**Lint.** Set `@typescript-eslint/consistent-type-imports` and
`@typescript-eslint/no-explicit-any` to errors in the frontend lint
configuration. Resolve findings in the files they identify; do not hide
orchestration code in a permissive configuration or add blanket disables.

**Types.** Enable `exactOptionalPropertyTypes` and
`noUncheckedIndexedAccess` in both the frontend and Kit TypeScript
configurations. Distinguish an absent optional field from an explicit undefined
value when constructing request and host option objects. Narrow indexed
lookups before use. Review serialized request shapes so stricter typing does
not silently change the wire contract.

**Components.** Add or complete shared Input, Select, and StatusNotice
components under the existing frontend baseline, reusing its primitive and
token conventions. Migrate ad hoc form and notice markup in cockpit and hosts,
including Replay selectors. Keep labels, refs, focus, controlled values,
disabled states, and alert/live-region behavior. The portable Kit must not
import application components.

Use the existing lint, typecheck, and repository-check lanes. Do not import
the pilot's separate style gate, Docker assertions, or production builds into
`make check`. Do not edit generated GECX artifacts to resolve local lint
failures.

---

## Invariants

1. No typecheck exclusions are added to conceal the affected runtime code.
2. Form replacement preserves values, focus, and accessibility semantics.
3. Shared components use tokens; the portable Kit stays independent of the app.

---

## Verification

| Req | Design mapping | Method |
|---|---|---|
| `55-strict-lint-rules` | Explicit lint rules | Frontend lint passes with both rules set to error; verify the effective configuration includes them. |
| `56-strict-typescript-flags` | Both TypeScript configurations | Frontend and Kit typecheck lanes pass with both flags enabled; relevant serialization tests retain their expected wire shapes. |
| `57-shared-token-form-components` | Baseline primitives and migrations | Existing cockpit/host tests cover staged drafts, labels, disabled controls, notices, and Replay selection; repository token checks pass. |

### Deviations

| Assumption or design point | What turned out true | What was done | Disposition |
|---|---|---|---|
| `57-shared-token-form-components` would replace every notice | The cockpit's typed degradation notice carries a `CompanionStatusPayload` contract that generic props would erase | `cockpit/assist/proactive/StatusNotice.tsx` keeps the typed API and delegates rendering to the shared `StatusNotice` (state→tone map) | Kept as a typed adapter; shared token styling preserved |
| Replay hosts vendor cockpit sources for standalone typecheck | The distribution manifest enumerates files, so new baseline components must be listed | Added the four new `baseline/components/ui` files to `repo-tooling/distribution/replay-hosts-files.json` | `test_vendor.py` materialized typecheck passes |
