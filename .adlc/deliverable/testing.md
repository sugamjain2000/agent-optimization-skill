# Testing

How this repo checks its work.

## Standing offline lanes (`make check` and `make ci`)

`make check` inspects the diff against `BASE_REF` (default `origin/main`) via `repo-tooling/checks/lanes.sh` and runs only the lanes touched by the change (`make check LANES=all` or `make ci` runs every lane). No lane starts a dev server, launches a browser, or requires GCP credentials.

| Lane | Scope | Checks executed |
|---|---|---|
| `repo` | Repository structure, provenance, design-system tokens, and public-hygiene boundaries (`repo-tooling/checks/check-repository.sh`) | Required scaffold files, `[storage].mode = "memory"` default, no vendored caches or customer identifiers, public registry lockfiles, raw-hex / arbitrary-pixel style gate, portable-unit import boundaries, UIM/core separation, `git diff --check` |
| `gateway` | `middleware/gateway/` (`companion-gateway`) | `ruff check .`, `mypy src` (`strict = true`), `pytest -q` (offline unit and contract tests across `access`, `backplane`, `calls`, `companion_tools`, `cues`, `judge`, `kit`, `media`, `presenter`, `provider`, `provider_events`, `runtime`, `telephony`, `uim`) |
| `replay` | `middleware/replay/` (`companion-replay`) | `ruff check`, `mypy src` (`strict = true`), `pytest -q` (pack compilation, recording validation, authored tools, presentation timeline, and UIM replay shapes) |
| `kit` | `middleware/client/` (`@gecx/companion-kit`) | `tsc --noEmit` (`exactOptionalPropertyTypes`, `noUncheckedIndexedAccess`) and `vitest run` (`core` reducer, `react` hooks, `replay`, and `uim` connector/host adapters) |
| `frontend` | `frontend/` | `eslint . --max-warnings=0`, `npm run typecheck` (regenerates `openapi.json` + `src/api/schema.d.ts` from `companion_gateway` and runs `tsc --noEmit`), `vitest run` (jsdom component and hook tests across `cockpit/`, `hosts/`, `media/`, `state/`), and `knip` |
| `distribution` | `repo-tooling/distribution/` | `pytest repo-tooling/distribution/tests -q` (consumer export templates and vendoring contract) |

## Frontend

- **Unit & component checks (`frontend/src/**/*.test.{ts,tsx}`)**: Run in Vitest (`jsdom`) as part of the `frontend` lane. Covers `RoomPreview` splash (`Invite a Caller`, caller-locked invite view) and `BackplaneView` operator configuration (`Surface Setup`, `Companion Binding & Readiness A1–A10`, `Call History & QA Judge`, and `People & Invites` roster), `PairedCallExperience` role/composer isolation, `ConsoleApp` presenter flows, `GuidedAgentApp` walkthroughs, `ReplayApp`, `UimAssistPanel` and React assist cards (`WorkflowCard`), and `VoiceMediaConnection` / `PresenterVoiceConnection` protocol state machines.
- **Schema contract (`npm --prefix frontend run typecheck`)**: Exports the FastAPI OpenAPI schema from `companion_gateway.tools.export_openapi` and compiles TypeScript types via `openapi-typescript` so any backend wire change fails `frontend` typechecking immediately.

## Middleware

- **Gateway (`middleware/gateway/tests/`)**: FastAPI `TestClient` / `httpx.AsyncClient` and unit tests with synthetic provider seams (`acceptance/hermetic_app.py`), in-memory and fake Firestore document backends, tenant RBAC/invite/hygiene tests, Cymbal brand seed validators, and deterministic audio/PubSub fixtures.
- **Client SDK (`middleware/client/tests/`)**: Vitest suites verifying `companion_event_v1` single-pass reduction, sequence/event-ID deduplication, tool approval state transitions, and `UiModulesConnector` lifecycle (`v1.17/common.js` + `v1.0/companion_agent.js`, `subscribeToConversation`, `synchronizeUimSummary`, `suggested-message-selected`) without importing `@gecx/companion-kit/core` inside `./uim`.
- **Replay (`middleware/replay/tests/`)**: Pytest suites verifying pack compilation (`manifest.json`, `frames.json`, `playback.json`, `checklist.json`), `sha256` evidence integrity against `recording-shapes/catalog.json`, and Socket.IO / proxy routes.

## On-demand verification scripts (`verify/`)

Checks that require a running server, a Chromium browser (Playwright), or live Google Cloud credentials live in `verify/` at the repository root and are run explicitly via their docstring `Run:` command—never inside `make check`:

- **`verify/verify_modalities_matrix.py`**: Boots `companion_gateway` (`hermetic_app`) and Vite and drives two independent Chromium contexts (`operator_ctx` + `participant_ctx`) through all 6 canonical Backplane Modality Presets (`replay_showcase`, `solo_chat_live`, `solo_voice_dual_mic`, `paired_co_sell`, `customer_tenant_pilot`, `twilio_phone_desk`), verifying server-persisted `/api/v1/backplane/runtime-profile` state, dynamic `<meta name="gecx:*">` propagation, 6-journey `READY` / `BLOCKED` status badges, and `/invite/<token>` caller seat confinement (`403 Forbidden` on `/api/v1/backplane/presets`).
- **`verify/verify_localhost_console.py`**: Boots `companion_gateway` (`hermetic_app` on `127.0.0.1:8181`) and Vite (`127.0.0.1:5173`) and drives Chromium through 7 suites: (1) `/join.html` splash & `BackplaneView` surface toggles + Call History & Gemini QA Judge, (2) paired two-browser Caller/Agent call & composer isolation, (3) `/demo.html` director, (4) `/guided.html` walkthrough, (5) `/catalog.html` gallery, (6) Agent `Invite a Caller` -> `/invite/<token>` two-browser call with caller seat lock & composer isolation, and (7) `BackplaneView` `A1`–`A10` readiness diagnostics + `People & Invites` roster management.
- **`verify/surface_permutations.py`**: Exercises `gecx:*` HTML `<head>` meta stamping (`composers`, `transport`, `seating`, `assist_view`) and live UIM connector mounting across surface permutations in Chromium.
- **`verify/replay_uim.py`**: Verifies standalone `companion-replay` against the real `www.gstatic.com/agent-assist-ui-modules` bundle in Chromium (Socket.IO room join, transcript sync, tool cards, private ask, rewind, and restart).

## Historical testing removal (2026-09-15)

Each retired suite names the commit that removed it so it can be recovered from Git history if needed:

- **Playwright browser acceptance suites** in `frontend/acceptance/` and the ten `frontend/playwright*.config.ts` files (`e37c375`).
- **Live chat and microphone acceptance** (`make live`, `make acceptance-live-voice`, `frontend/acceptance/live-loopback.spec.ts`, `presenter-voice.spec.ts`, `paired-voice.spec.ts`) (`e37c375`, `788d035`).
- **Legacy Make test targets** (`acceptance-*`, `kit-uim-smoke`, `replay-dist-check`, `replay-validate`, `headless-runner-validate`) (`50a8995`, `aa1d3ee`).
- **Provider push ingress tests** (`test_provider_events_auth.py`, `test_provider_events_routes.py`), retired when Companion event ingestion standardized on Cloud Pub/Sub streaming pull.
