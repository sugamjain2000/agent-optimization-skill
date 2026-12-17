# UIM transport — how Google UI Modules talk to this service

Google's `agent-assist-companion-agent` element is not a REST widget. It loads
Google's own connector (`common.js`, `companion_agent.js` from gstatic), which
opens a Socket.IO channel to a notifier, then drives Dialogflow-shaped
`v2beta1` calls (`analyzeContent`, `suggestConversationProfile`,
`searchKnowledge`, workflow steps) against whatever origin its token names.
The old in-page bridge — fabricated event bus, postMessage state injection,
`companion-replay-uim.html` frame — is deleted. Both live and replay now feed
the module through that connector contract, which is the only path Google
documents for it.

## The three pieces under `/api/v1/uim`

Mounted on the gateway only when `[uim]` configuration makes the runtime
`uim_ready`; absent config means no mount and the surface falls back to React.

- **Socket.IO notifier** (`companion_gateway/uim/notifier.py`) —
  `socketio.ASGIApp` mounted at `/api/v1/uim`, Engine.IO owning
  `api/v1/uim/socket.io`. The provider relay at event-commit time forwards
  decoded provider payloads into the conversation's room; join/remount and
  per-room sequencing follow the same semantics the replay notifier uses.
- **Token mint** (`uim/token.py`) — `POST /api/v1/uim/notifier-token` issues
  a short-lived JWT off `UimSessionAuthority`, binding the caller's session to
  one conversation. The module presents it on its socket join and its REST
  calls; the authority refuses tokens for conversations the session does not
  own (`bound_conversation_lookup`).
- **Dialogflow proxy** (`uim/proxy.py`) — a catch-all
  `api_route("/{path:path}")` answering the module's provider-shaped calls.
  Standby/structural reads are answered locally; real analysis forwards to
  Dialogflow; native workflow stepper actions are answered by
  `uim/workflows.py` from the shared `CompanionToolService` state machine, so
  browser-authored provider JSON never leaves the gateway.

## What the module consumes

Two deliveries coexist deliberately. The **typed browser contract**
(`companion_event_v1`, SSE + sequence replay — see `event-contract.md`) feeds
the React host; it stays privacy-safe and never carries raw provider
payloads. The **notifier** is the module's own contract: it relays the decoded
provider event verbatim, because that is what Google's connector parses. One
ingress (`provider_events/pull.py`) commits both.

## Replay rides the same contract

`middleware/replay/src/companion_replay/uim_runtime/` re-implements the same
URL and event surface with no provider at all:

- `notifier.py` — Socket.IO rooms keyed by synthetic conversation names under
  `projects/replay/locations/global`.
- `token.py` — replay-local JWT mint; same request/response shape.
- `proxy.py` — answers `analyzeContent` from the pack's scripted `Ask`/`Reply`
  rows and workflow actions from the shared state machine.
- `tape.py`/`player.py` — the pack's authored beats compile to
  provider-shaped envelopes; the player holds a step cursor, delivers the
  prefix, and on backward seek remounts the module and re-delivers.
- `runtime.py` — `ReplayUimRuntime` composes all of it off a validated
  library; control routes (`/api/replay/uim/{play,pause,seek,restart,status}`)
  sit on the replay router.

`frontend/src/hosts/replay/ReplayUimCockpit.tsx` mounts the real
`<agent-assist-companion-agent>` via `mountUim` inside the cockpit's assist
column against whichever of these two runtimes answered its status probe —
live or replay. The module cannot tell the difference; that parity is the
point.

## Surface composition: the `gecx:*` index.html metas

A consumer should not need a second build to offer a different cockpit. The
deployment declares its surface once in `[surface]` (`console.config.toml`),
and `companion_gateway/surface.py` stamps it as `<meta name="gecx:*">` tags
inside `<head>` of every served `*.html` (`stamp_surface_metas`, emitted with
`Cache-Control: no-cache`). Hosts read them synchronously before hydration via
`surfaceFlags()`.

| Meta | Source | Values | Effect |
|---|---|---|---|
| `gecx:companion-ui` | build's `assist_view` | `uim` / `react` | Which assistance renderer mounts. |
| `gecx:composers` | `[surface].composers` | `both` / `agent-only` / `none` | Which text composers the presenter surface mounts (`none` = audio-only). |
| `gecx:transport` | `[surface].transport` | `browser` / `chooser` | Fixed BiDi mic, or the operator's `AudioTransportChooser` (browser mic / paired browser / Twilio phone, phone gated on readiness). |
| `gecx:seating` | `[surface].seating` | `paired` / `single-player` | Whether a caller may seat in a second browser, or one presenter plays both roles. |

Values are closed Literals from typed config, so stamped strings are always
safe literals. The replay package stamps the same registry independently
(`ReplaySurface` defaults `none`/`browser`/`single-player`/`uim`) so the
standalone bundle composes itself without gateway config.
