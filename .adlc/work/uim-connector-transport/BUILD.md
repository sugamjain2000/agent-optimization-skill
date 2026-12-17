# Build: UIM connector transport (option 3)

- **Status:** active 2026-09-16; supersedes the paused voice-pilot batch as the
  next integration order — units 06–11 resume after the transport lands and are
  re-baselined against it.
- **Goal:** the console's Google UIM surface consumes real provider events
  through a Socket.IO notifier fed at ingress commit, calls Dialogflow through
  a gateway proxy, and the fabricated bridge stack is deleted; replay renders
  packs through the same path; Twilio phone-in joins the operator's audio
  choices alongside browser mic and paired second-browser.
- **Finish:** every work package below merged to `integration/voice-pilot-ports`
  with its lanes green; `make ci` green on the candidate; a `verify/` browser
  run showing module-through-notifier end to end; PR to `main` opened — not
  merged, not deployed.
- **Contract:** [the port spec](../../spec/uim-connector-transport.md) — seam
  map, invariants, fixed URL/token contract both sides build against.
- **Workers:** subagents in isolated worktrees under `../.worktrees/<name>`,
  one package each, reporting branch + lane output; supervisor reviews every
  diff before merge.

## Work packages and merge order

| Order | Package | Branch | Worktree | Status |
|---:|---|---|---|---|
| 1 | A — gateway substrate: notifier, token, UIM proxy, standby, ingest relay | `port/gateway-uim-substrate` | `aa-gateway` | **merged** `2061a1a` — 47 new tests, `[uim]` config, JWT mint off session key |
| 1 | B — kit `src/uim` port, live mount, runtime mode, bridge + replay-frame deletion | `port/kit-uim-mount` | `aa-kit-uim` | **merged** `49f181e` — net −3,410 lines; connector/host/runtime port; README conflict resolved for connector docs |
| 1 | Unit 09 — docs/ops records (existing spec, docs-only) | `unit/09-docs-ops-records` | `aa-unit9` | **merged** `086ed45`; all four rows verified — row 49 readback after operator `gcloud` reauth: `cpu-throttling=false`, concurrency 80, minScale=maxScale=1 on rev `…-1-00003-nem` |
| 1 | D1 — Twilio leg backend: `companion_gateway/telephony/`, webhooks, media bridge, call audio-source field | `port/telephony-leg` | `aa-telephony` | **merged** `2d94cb6` — 21 new tests (1138 gateway total); `audioTransport` on CallRecord; `[telephony]` env-only config; foreground takeover after second worker death |
| 2 | C — replay renderer: packs→notifier, cursor/beats/seek, scripted replies | `port/replay-uim-runtime` | `aa-replay` | **merged** — `companion_replay/uim_runtime/` (tape/player/notifier/proxy/runtime, 1.7k lines, 27 tests), `ReplayUimPanel` mounts the real connector, `verify/replay_uim.py`; rebased over D2 with 7 overlap conflicts resolved for integration; `ServingRevisionLabel` dropped from standalone ReplayApp (replay-only source boundary) |
| 2 | D2 — surface meta + operator audio chooser (stamp `[surface]`→`gecx:*` metas, `surfaceFlags()` reader, chooser, composer/seating flags) | `port/surface-audio-chooser` | `aa-surface` | **merged** — `SurfaceConfig` closed registry, `stamp_surface_metas` on all `*.html`, vendored `surfaceFlags()` in replay-hosts manifest, `AudioTransportChooser` (paired renders as `/join.html` link — presenter calls can't carry `paired_browser`), `audioTransport` threaded to start-call |
| 3 | Unit 06 — voice media reliability | `port/aa-unit6` | `aa-unit6` | **merged** — `to_thread` on durable media reads, `BoundedPcmQueue.shed_to_fit` + provider-stream shed, paired-side reconnect coverage; rows 21/35/41/42 already met, spec re-baselined 2026-09-16 |
| 3 | Unit 07 — provider events + citations | `port/aa-unit7` | `aa-unit7` | **merged** `c948889` — typed `source_kind`, content dedup, REQ-20 bounded retry with durable first-seen + `expired` receipt + audit event, 12 tests |
| 3 | Unit 08 — live workflow actions | `port/aa-unit8` | `aa-unit8` | **merged** — `uim/workflows.py` answers native stepper actions at the proxy from the shared SOP machine (33 tests); presenter `workflow-capture` route; `useLiveConsole` off the local blackboard |
| 3 | Units 10+11 — layout polish + frontend standards | `port/aa-unit10-11` | `aa-unit10-11` | **merged** `b27f29e` — shared baseline form components (Input/Select/Textarea/StatusNotice) adopted across controls, `ServingRevisionLabel` on all hosts, strict TS flags + lint; 106 files, lanes green |
| 4 | Exec demo slice — vendor bump + shell integration; replay surface meta arrives via vendored units, portal flags are thin shell hand-edit | `a215f98` pin | exec repo | **done** `57031c2` in `gecx-executive-demo` — `aa-companion` re-pinned to `a215f98` (post-`const` lint fix), forced sync carried `uim_runtime/` + `ReplayUimPanel`/`uimApi` and deleted the fabricated bridge + iframe files; `shell/api` composes `ReplayUimRuntime` off the merged library (token, proxy, controls, socketio mount); `ReplayCockpitHost` got the upstream probe + Live-module switch; `verify/replay_uim.py` ported — browser verify PASS |

## Decisions made during port

- Pull ingress (`provider_events/pull.py`, REQ-H4) stays; the notifier relays
  `DecodedProviderEvent.payload` verbatim at ingest, alongside the normalized
  event-log commit — same dual-consumption shape as the pilot's `deliver()`.
- The event log + SSE stream stay for the kit path; Socket.IO is a second
  delivery tail and a new gateway dependency (`python-socketio`).
- The replay host's React `PresentationPlayer` survives the bridge deletion;
  the fabricated UIM `replay-frame` path goes away in package B and is rebuilt
  on the notifier in package C.
- The verification migration is already done on this branch — no separate
  evidence-sweep package; any remnants get folded into final review.
- ~~The pilot's server-stamped `<meta name="gecx:companion-ui">` is deliberately
  not ported~~ — **superseded by D2**: `[surface]` config now stamps the full
  `gecx:*` meta set (`companion-ui`, `composers`, `transport`, `seating`,
  `surface`, `renderer`) on every served `*.html`, and `surfaceFlags()` reads
  it. The non-port rationale below still explains why the tag didn't ride the
  original B merge.
  - ~~this console serves its own single build so the tag could only
    restate the bundled `assist_view` default, and the gateway sets no CSP that
    needs to agree with it.~~
- Real-provider ingress is pull-only (`provider_events/pull.py`); push ingress
  was rejected as extra public surface with no demo-console need. One `ingest`
  contract serves all event sources.

## Final state — 2026-09-16

All packages merged on `integration/voice-pilot-ports`; exec slice delivered.

- **Gates:** `make ci` green on the candidate — gateway 1195, live-companion 67,
  kit 178, frontend 481 tests; tsc, lint, knip, distribution, both frontend
  builds clean.
- **Browser verify (console):** `verify/replay_uim.py` PASS against the real
  gstatic module — mount, notifier transcript, guidance, scripted reactive ask
  through the proxy, tool gate, backward/forward seek, restart, no page errors.
- **Browser verify (exec):** `gecx-executive-demo/verify/replay_uim.py` PASS —
  same assertions against the vendored runtime; report under its
  `verify/results/replay_uim` (ignored).
- **Exec commit:** `57031c2`, pin `a215f98` (includes the upstream `const`
  host fix and the theme-ref mount read the vendored-lint records needed).
- **Known non-blocking:** `VITEST_MAX_WORKERS` flake only under parallel lanes
  (J=1 stable); stale `voice_smoke_fixture` process on port 8181 (operator
  cleanup); frontend bundle >500 kB warning; 4 npm audit advisories.
- **Stop state:** integration branch carries all work; PR to `main` is the
  finish condition and awaits Bobby's go.
- **Register follow-up (needs authority):** `docs/requirements/companion-replay.md`
  rows `console-replay-mode`, `actual-google-renderer`, `module-ready-state`,
  `module-prefix-reset`, `module-isolation`, `module-command-validation`,
  `renderer-position-parity`, `module-failure-recovery`, `no-live-fallback`,
  `workflow-placement`, `module-supplements` were authored against the deleted
  frame/postMessage renderer — several EARS texts now describe a mechanism that
  no longer exists (`actual-google-renderer` even forbids constructing the live
  connector, which is now exactly what happens, replay-local). The rows are
  satisfied more strongly by the connector path and `verify/replay_uim.py` is
  real evidence, but the EARS text and evidence column need rewording before
  Verified lines can honestly be written; that register is authority-gated, so
  the rewrite is queued for Bobby's approval rather than done in this build.
