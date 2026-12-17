# UIM connector transport port

Decision, 2026-09-16: adopt the transport proven in `aa-companion-voice-pilot`
(option 3). The Google UI Modules companion surface stops consuming fabricated
browser-side bus events. It receives real provider events through a Socket.IO
notifier fed by the durable ingress commit path, and calls Dialogflow through a
gateway-owned proxy. The kit's bridge stack is deleted. This file is the port
contract: the seam map, the work packages, and the decisions that bind them.

The pilot repository is the reference implementation. When this spec says
"pilot," it means `/Users/loso-mac/devdrive/Projects/work/gecx-projects/aa-companion-voice-pilot`
at commit `0b8b685` or later; its `.adlc/spec/replay-through-notifier.md` and
`.adlc/spec/companion-ui-mode.md` carry the detailed semantics being ported.

## What stays

- **Pull ingress is the standard** (`provider_events/pull.py`, REQ-H4):
  provider events arrive only by long-polling Pub/Sub subscriptions. No push
  endpoint is added now or held open for later — pull is what lets `make dev`
  run with no public surface or tunnel, which is how this console is tested.
  The single ingest contract is `ProviderEventApplication.ingest`: pull for
  real provider events, the replay player for packs, synthesized events for
  standby — every event takes the same normalized-commit + raw-relay path
  regardless of source.
- **The event log and SSE stream** (`runtime/store.py`, `events/stream.py`):
  the kit's normalized-envelope path to browsers is unchanged. The notifier is a
  second delivery tail, not a replacement.
- **The call/room model** (`calls/`, `presenter/`, `media/`): one room with
  Caller and Agent roles, presenter authority, standalone and paired hosts.
  The new seams plug into it; they do not adopt the pilot's exclusive-session
  model.
- **Replay packs** (`middleware/replay`): pack format, admission validation,
  SHA-256 artifact identity, and the exec-demo vendored units are contracts.
  Only the renderer changes.

## Target architecture

1. **Notifier.** A `python-socketio` ASGI layer relays raw provider payloads
   to rooms keyed by the provider conversation resource name. Membership is
   authorized against the call's bound conversation; a short-lived token route
   mints join credentials. `wait_for_join` lets replay/rewind paths block until
   a freshly mounted module has joined. Reference: pilot
   `backend/uim_connector/notifier.py`, `token.py`.
2. **Dual consumption at ingest.** `ProviderEventApplication.ingest` (and the
   BiDi transcript path) relays `DecodedProviderEvent.payload` verbatim to the
   notifier room in addition to committing the normalized record to the event
   log. Normalization stays for the kit; the raw payload is what UIM renders.
   This mirrors the pilot's `push.deliver()` split: same input, two consumers.
3. **UIM proxy.** A gateway router proxies the module's Dialogflow calls
   (`v2beta1` conversations, participants, `analyzeContent`, `:complete`,
   answer records, suggestion lookups) with ADC auth and an allow-list.
   Conversations the gateway synthesized — standby and replay — are answered
   locally; nothing synthetic reaches Dialogflow. Reference: pilot
   `backend/uim_connector/proxy.py`.
4. **Standby conversation.** A reserved synthetic conversation that reads
   locally (canned conversation/participant/lifecycle) so a host may keep the
   module mounted before a real call binds, and so replay has a permanent
   container. Standby is display-only (`inert`) until a call binds.
5. **Kit `src/uim/`.** Google's `UiModulesConnector` client lives here: the
   Socket.IO client, proxy base configuration, token fetch, subscription
   timing. It mounts `<agent-assist-companion-agent>` and initializes the
   connector; it never imports the core reducer. The bridge stack —
   `bridge.ts`, `analyze-content-adapter.ts`, `module-fields.ts`,
   `conversation.ts`, `guidance-feed.ts`, `sourceDisclosure.ts`,
   `toolSubmission.ts` — is deleted along with every consumer. Reference: pilot
   `companion-kit/src/uim/` (`connector.ts`, `host.ts`, `moduleRuntime.ts`,
   `styles.ts`, `theme.ts`, `index.ts`).
6. **Runtime UI-mode resolution.** The cockpit's React-vs-UIM choice resolves:
   explicit host prop → `localStorage` override → server-served meta tag →
   build default → `uim`. The serving route stamps both the meta tag and the
   CSP from one read, so they cannot disagree. Reference: pilot
   `backend/companion_runtime/mode.py`, `frontend/src/.../companionUi.ts`.
7. **Replay through the notifier.** The replay host binds a synthetic
   conversation, plays the pack's event sequence through the real
   ingress→notifier path, and navigates by cursor: beats/checkpoints, forward
   and backward seeks with canonical prefix truncation, module remount on
   rewind, scripted reactive answers matched on the private-ask query text.
   `frontend/src/cockpit/assist/uim/replay-frame.ts` and its fabricated bus
   calls are deleted. The pack remains the authored artifact; a compile step
   maps pack steps to notifier envelopes. Reference: pilot
   `backend/portal/replay.py`, `.adlc/spec/replay-through-notifier.md`.

   **Placement decision (2026-09-16):** the replay-side UIM runtime — a
   self-contained Socket.IO notifier, a local-only proxy answering every
   module call from the pack, and the pack player — lives inside
   `middleware/replay`'s `companion_replay` package surface, not the gateway.
   Replay is fully synthetic: its notifier needs authenticated joins but no
   real-conversation authorization and no ADC upstream, so a shared
   implementation would only couple it to gateway machinery it never uses.
   `gecx-executive-demo` mounts `companion_replay.app.build_router` directly in
   its `shell/api`; keeping the runtime inside the vendored unit means the
   downstream slice arrives on a plain vendor-sync. The replay notifier shares
   the URL and event contract with the gateway's live notifier but is its own
   code — same contract, independent implementation.
8. **Operator transport selection.** The console host offers the call's audio
   source as a first-class choice: browser microphone (existing BiDi path),
   paired second-browser caller (existing paired host), or Twilio phone-in
   (ported from the pilot's `backend/telephony/`). One call uses one audio
   path; the choice is recorded on the call and drives which ingress and
   controls mount.

## Work packages

Each package is one branch in its own worktree, one agent, one merge. Lanes
follow the root `AGENTS.md` table; a package is done when its lanes pass and
its verification is written on the requirement row it touches.

| WP | Scope | Depends on | Finish condition |
|----|-------|------------|------------------|
| A | Gateway substrate: notifier, token route, UIM proxy, standby conversation, ingest-time relay, socketio ASGI mount | — | Headless: a synthetic conversation receives a relayed suggestion through socket.io; proxy answers standby reads locally; `make check LANES=...` green |
| B | Kit `src/uim/` port + live cockpit mount + runtime mode resolution + bridge deletion | A (contract), lands with it | Live console host mounts module through connector against standby; no bridge imports remain; kit + frontend lanes green |
| C | Replay renderer: pack→envelope mapping, cursor/beats/seek, scripted replies, `replay-frame.ts` deleted | A + B | Replay host plays a pack through the notifier in a real browser; seek back drops future state; `verify/` script green |
| D | Twilio phone-in leg + surface meta + operator audio chooser | A | Inbound Twilio call binds a call, audio bridges to the participant stream; `[surface]` config stamps `gecx:*` metas; chooser offers mic/paired/phone within what the surface exposes; gateway + frontend lanes green |
| E | Verification-style sweep: requirement rows carry Verified lines naming `verify/` scripts; no evidence folders as proof | — | `grep` clean; docs consistent with AGENTS.md |

Exec demo follows separately after merge: bump `aa-companion.toml` pin,
`make vendor-sync`, wire notifier + mount into its shell. Its slice is the
replay path only — it vendors `replay` and `replay-hosts`, so it needs WP-C's
output, not the live gateway.

## Invariants

- The module only ever sees real provider-shaped events or explicitly
  synthetic standby/replay ones answered locally. No fabricated bus layer.
- The browser receives typed, privacy-safe events — the existing contract.
- Raw payloads relay to the notifier only inside the authenticated room for
  the bound conversation; standby and replay rooms carry synthetic content
  only.
- The kit's dual-loop and no-client-tool-execution boundaries are unchanged.
- UIM mode never shows React assistance cards beside the module; the React
  path remains for non-UIM hosts and the catalog.
- `python-socketio` joins the gateway's dependency surface through `uv add`;
  the ASGI composition mounts it without disturbing the HTTP routes.

## Open deviations to resolve during the port

- The console normalizer is authoritative for the kit; if any UIM-relevant
  field is lost between raw payload and normalized record, the notifier keeps
  relaying raw — never reverse-engineer fields back into the record.
- The pilot's push ingress does not port: its product exposes a public Twilio
  endpoint already, so push costs it nothing. The console family standardizes
  on pull; a deployment that ever needs push adds a subscription-type peer
  behind the same `ingest` contract, not a second pipeline.
- `middleware/replay`'s `evidence.py`/`contract_evidence.py` are domain
  modules (pack admission evidence), not proof folders — they keep their
  names. WP-E's sweep covers requirement rows and proof artifacts, not domain
  vocabulary.

## Surface meta — adopted, part of WP-D

The pilot's server-stamped `<meta name="gecx:companion-ui">` generalizes into
the console's **surface-composition primitive**: typed `[surface]` config in
`console.config.toml` stamped into the served HTML as `gecx:*` meta tags by
`frontend_entrypoint`. Rationale: mount-time decisions (which composers exist,
is this surface audio-only, which seatings are allowed) need their flags
synchronously before hydration — a meta is the only transport that is free,
synchronous, and view-source inspectable; a JSON endpoint cannot beat it for
this job. It also splits cleanly from runtime control: **the deployment
composes the lego blocks (meta), the presenter drives within them (runtime
controls)** — the audio chooser is `transport = "chooser"`.

Registered flags (the contract is closed — new flags are a schema field, one
meta read, and a spec row here, never a free string):

| Config key | Values | Meta | Effect |
|---|---|---|---|
| `surface.composers` | `both` / `agent-only` / `none` | `gecx:composers` | `both` = single-player one-browser both-roles; `none` = audio-only surface |
| `surface.transport` | `chooser` / `browser` / `paired` / `phone` | `gecx:transport` | `chooser` = operator picks at runtime; a fixed value pins it |
| `surface.seating` | `paired` / `single-player` | `gecx:seating` | paired room vs one presenter playing both roles |
| `assist_view.default` | `google-ui-modules` / `react` | `gecx:companion-ui` | existing resolver, now stamped alongside |

Frontend reads them through a `surfaceFlags()` sibling of `resolveCompanionUi`
sharing its precedence chain (explicit prop → `localStorage` → served meta →
build default → fallback). The UIM-mode meta is *not* redundant under this
reading even though the bundle knows its own `assist_view` default: stamping
keeps every flag on one transport and lets a consumer that serves a different
composition reach it without rebuilding.

**Downstream placement is part of the contract.** The `surfaceFlags()` reader
must live under `frontend/src/hosts/replay/` so the `replay-hosts` manifest
carries it, and the replay runtime's served page must stamp its own metas —
then `gecx-executive-demo` inherits the whole primitive through `vendor-sync`
with zero shell changes for its replay surface. Flags on its other pages are
its own thin hand-edit (`shell/api` stamps the same tag names); it never
forks the reader.
