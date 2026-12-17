# Configure and run a customer build

The console loads one build from `demo-build/03-build/`. Customer package
selection is removed. The three content areas are:

| Area | Inputs |
|---|---|
| `front-end/` | `demo.toml`, branding, customer card, caller scenarios and Companion example prompts. |
| `live-companion/configure/` | Versioned guidance YAML, knowledge and tools app. Synthetic tool data lives in `tools-app/fixtures/`. |
| `companion-replay/` | One folder per authored replay plus `replay-library.json` for the dropdown. The worked example also retains a guided capture in `recordings/`. |

Front-end files and tool fixtures are validated at backend startup. Empty
member/workflow collections are valid in the neutral starter; a lookup against
an empty directory returns unavailable. The supplied business-tool schemas are
member-service examples; replace their implementation and fixtures together
when a customer needs a different integration.

## Run the current build

From the repository root, use `make dev-backend` and `make dev-frontend` in
separate terminals. Open the console on `http://127.0.0.1:5173`.
For authored Replay, run `make replay-build` then `make replay-dev`.
The main build includes a minimal editable story and its dropdown list in
`replay-library.json`. Add named stories to that list, then use
`make replay-library-dev`. The full console also mounts Replay at `/api/replay`.

## Rehearse the worked example

Pass `BUILD_DIR=demo-build/demo-example/03-build` to both `make dev-backend`
and `make dev-frontend`. Use the same override with `make frontend-build`
when building the example's static recordings. Example Replay commands accept
the same `BUILD_DIR` override.

Direct process launches use `CONSOLE_BUILD_DIR` for the same purpose. Relative
paths resolve against the repository root in both Python and Vite, regardless
of their working directory. Set the same build directory for both processes.
An unset override always uses the main customer build; there is no example fallback.

## Choose the Assist view

Set this table in `front-end/demo.toml`:

```toml
[assist_view]
default = "custom" # or "google-ui-modules"
allow_switch = true
```

**Custom UI** uses the repository's React components. **Google UI modules**
uses Google's components in the same assistance panel. With `allow_switch = false`,
the chosen default is fixed and the selector is hidden. Both choices use the same
conversation or Replay story; no second copy of customer content is needed.

The setting applies to the standalone console, paired agent seat, director,
guided recording and Replay. Switching keeps the active live session, transcript,
and agent message draft; Replay keeps its position and pauses timed playback while
the panel changes. A selection lasts for the current page; a new page starts with
the configured default. `/join-uim.html` redirects to `/join.html`.

Vite embeds these settings into both frontend builds, including standalone Replay,
which does not fetch live configuration. Editing the TOML restarts the development
server; rebuild static output after changing it. Use the same `BUILD_DIR` for
`make frontend-build` or `make replay-build` as for the service.

Google's components load from its CDN and require network access. Live
assistance mounts the module through the connector contract — the Socket.IO
notifier, token mint and Dialogflow-shaped proxy under `/api/v1/uim`
([uim-transport.md](../reference/uim-transport.md)); Replay supplies recorded events
through the same contract via the replay-local runtime. Presentation choice
does not change the backend mode or provision a Companion.

## Compose the surface (`[surface]` and the `gecx:*` metas)

One build can serve several cockpit shapes. `console.config.toml`'s
`[surface]` table declares what this deployment mounts; the gateway stamps it
as `<meta name="gecx:*">` tags inside `<head>` of every served `index.html`
(and every other page), and hosts read them before hydration:

```toml
[surface]
composers = "both"        # both | agent-only | none
transport = "browser"     # browser | chooser
seating = "paired"        # paired | single-player
```

- **`composers`** — which text composers the presenter surface mounts.
  `both` is the standalone one-browser both-roles console; `agent-only`
  mounts just the agent composer; `none` is an audio-only surface.
- **`transport`** — the voice audio path. `browser` pins the presenter's BiDi
  microphone. `chooser` exposes the runtime operator control — browser
  microphone, paired second browser, or Twilio phone (phone appears only when
  `[telephony]` reports ready).
- **`seating`** — `paired` lets a caller seat in a second browser window;
  `single-player` has one presenter play both roles (demo-presentation mode).

The metas ride every served page rather than being baked into the bundle, so
the same build serves a paired cockpit at one deployment and a single-player
phone-in surface at another by config alone. The standalone Replay service
stamps the same registry from its own `ReplaySurface` defaults — see
[uim-transport.md](../reference/uim-transport.md#surface-composition-the-gecx-indexhtml-metas).

`verify/replay_uim.py` checks the module path end to end in a real browser:
mount through the connector, notifier events, a scripted reactive ask through
the proxy, tool gate, seek and restart. It needs CDN access, makes no live
provider calls, and is never run by `make`.

## Browser content boundary

`GET /api/v1/demo` returns the validated public demo descriptor.
`/demo-recordings/<filename>.json` serves only recording files from the current
build in local development and the frontend output. It does not serve the tools
app, environment files or arbitrary build JSON. In `front-end/demo.toml`,
`golden` is an optional recording filename. A missing selected recording fails
validation; an omitted selection displays a clear unconfigured guided view.

Replay story identities and the versioned recording format retain their existing
wire fields. They identify stories, not selectable customer directories.
Shared runtime code remains in root `frontend/` and `middleware/`; capability
and EXEC compatibility fixtures live in `middleware/replay/tests/fixtures/`.

## Cymbal vertical starter seeds (`demo-build/brands/`)

For live Companion + CXAS builds and best-practice reference architectures,
`demo-build/brands/` bundles three self-contained Cymbal verticals with zero
external webhook dependencies:

| Brand | Customer Persona | CXAS Inline Python Tools (`tools.py`) | Private GA Workflows (`workflows/*.json`) |
|---|---|---|---|
| `cymbal-bank` | **Jordan Lee** (`ACCT-88412`, Platinum Checking & Visa Signature) | 6 tools (`lookup_customer_profile`, `lookup_transactions`, `file_transaction_dispute`, `issue_provisional_credit`, `reissue_card`, `waive_fee`) | `cymbal-bank-dispute-transaction`, `cymbal-bank-card-replacement`, `cymbal-bank-fee-waiver` |
| `cymbal-mobile` | **Alex Morgan** (`MOB-44910`, Unlimited Plus 3-line family plan) | 6 tools (`lookup_subscriber`, `check_network_outage`, `apply_bill_credit`, `provision_international_pass`, `troubleshoot_esim`, `upgrade_plan`) | `cymbal-mobile-billing-dispute`, `cymbal-mobile-roaming-pass`, `cymbal-mobile-esim-activation` |
| `cymbal-direct` | **Sam Rivera** (`DIR-77204`, Cymbal+ Member, Order `#ORD-90214`) | 5 tools (`lookup_order_status`, `check_carrier_tracking`, `issue_replacement_order`, `process_instant_refund`, `apply_loyalty_credit`) | `cymbal-direct-damaged-item-replacement`, `cymbal-direct-late-delivery-refund`, `cymbal-direct-return-exchange` |

Each brand directory includes:
- `brand.json` — brand metadata, language, and Companion `END_OF_UTTERANCE` skill trigger configuration
- `tools.py` — deterministic inline CXAS Python functions (`ast`-validated with embedded seed data)
- `virtual_agent.json` & `virtual_agent_instruction.txt` — Act 1 CXAS `Root_agent` configuration that handles Tier-1 lookups and escalates Tier-2 issues via `end_session` (`session_escalated=true`) into the gateway's `seed_warm_handoff` flow
- `workflows/*.json` — Private GA `companionAgentWorkflows` definitions exercising all 5 step types (`SYSTEM_ACTION`, `INFORMATION_COLLECTION`, `MANUAL_ACTION`, `INFORMATIONAL_MESSAGE` with `verbatim: true`, and `END_WORKFLOW`)
- `persona.json` — Virtual Customer persona brief and `director_chips` for live steering
