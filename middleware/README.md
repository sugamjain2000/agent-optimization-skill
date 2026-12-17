# Middleware: gateway + client + replay

Three packages, two boundaries.

- **`gateway/`** — the Python FastAPI service (`companion-gateway`, package
  `companion_gateway`). Owns the provider connection (Dialogflow/Agent
  Assist), call lifecycle, access/session authority, and the `/api/v1/kit/*`
  and `/api/v1/companion-tools/*` routes. Server-side reference implementation
  of the wire contract. Inside it, `companion_gateway/cues/` is the
  **CueService** — deterministic cue bundles (`bundles/*.yaml`) that mute
  upstream suggestions and fire canonical events on live STT triggers. It
  lives inside the gateway because it rides the live call path; see
  `src/companion_gateway/cues/README.md` for authoring.
- **`client/`** — the TypeScript SDK (`@gecx/companion-kit`, subpaths `./core`,
  `./react`, `./uim`, `./assistant-ui`). Owns the browser-side
  `companion_event_v1` types, the headless client, the state reducer, and the
  React/assistant-ui/UIM adapters. Source-only — consumed from source, never
  from a built `dist`.
- **`replay/`** — the standalone Replay service (`companion-replay`, package
  `companion_replay`). Owns pack compilation, admission, and serving of
  recorded conversations — no live leg, so it stands alone and vendors to
  consumers as a unit.

## The one-version rule

`gateway` and `client` carry one version between them, bumped together. A wire
change (anything crossing `/api/v1/kit/*`, `/api/v1/companion-tools/*`, or
`companion_event_v1`) updates both ends and `docs/reference/event-contract.md` in the
same commit — never one side alone.

## Consumer

`frontend/` is the sole consumer: it hosts the cockpit UI, resolves
`@gecx/companion-kit` from `middleware/client/src` (see `frontend/vite.config.ts`
and `frontend/tsconfig.json`), and proxies `/api` to `middleware/gateway` in
development. Neither middleware package imports from `frontend/`.
