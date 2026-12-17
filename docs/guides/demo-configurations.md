# Demo configurations — situations and the knobs that compose them

How to configure the console for each kind of demo. The product contract
(`../requirements/consumer-contract.md`) owns *what is delivered*; this guide
owns *which combination you pick for a given room*.

There are no preset files. Every situation below is a row you read, a few
values you set in `console.config.toml` (or a deployment-owned
`CONSOLE_CONFIG`), and a restart.

## The three axes

Every demo is one cell in a three-axis grid. Pick a value on each axis and
the situation is defined. Do not invent compound mode names outside these
three axes.

| Axis | Question | Values |
|---|---|---|
| **Seating** | Who is talking? | `single-player` — one person drives both roles in one browser. `paired` — a second human joins from another browser. `telephony` — the caller is on a real phone. |
| **Assist source** | Where do assists come from? | `live` — real Dialogflow/Agent Assist. `cues` — a deterministic cue bundle on top of a live or synthetic leg. `synthetic` — the hermetic offline provider. `replay` — a compiled pack; no live leg at all. |
| **Modality** | Chat or voice? | `chat` — text composers. `voice` — real audio (browser mic or phone). |

Two secondary knobs ride along: `companion-ui` (`uim` is the shipped default;
`react` is the dormant fallback, swapped by redeploy) and `composers`
(`both` / `agent-only` / `none` — `none` is the audio-only surface).

### Proactive vs. reactive vs. teleprompter behavior across `Assist source`

| `Assist source` | Proactive assists (transcript turns) | Reactive inquiries (`Ask Companion`) | Teleprompter chips (`prompt`) |
|---|---|---|---|
| **`replay`** | Compiled tape frames (`frames.json`) | Authored replay Q&A on checkpoint cursor | Locked to tape step (`Next` / `Back`) |
| **`cues`** | `cueService = ON`: Upstream proactive suggestions suppressed; single-word triggers fire authored cards | **`cueService` first, live provider fallback**: matches `speaker: reactive` cues first; unscripted curveball questions forward to live Dialogflow `:analyzeContent` when connected | Next unfired rule's `prompt` highlights above `caller`, `agent`, or `reactive` input |
| **`live`** | `cueService = OFF`: 100% live Dialogflow / CES Companion (sanitized via `uim/sanitize.py`) | 100% live Dialogflow / CES `:analyzeContent` (`preserve_on_topic_pivot=True`) | Optional pre-written prompts to click/read through a call against live AI |
| **`synthetic`** | Hermetic offline provider (`make offline`) | Hermetic offline synthetic response (or `cueService` when toggled ON) | Optional pre-written prompts |

## Situations

### Solo — one person, both roles

The most common working configuration. `seating = "single-player"`,
`composers = "both"`: two composers sit under the transcript — one is the
customer, one is the agent — and the operator drives both sides.

| Situation | Grid | Configuration |
|---|---|---|
| **Solo chat, canned** | single-player × synthetic × chat | `make offline`. No credentials, works on a plane. Everything except a real provider round-trip works. |
| **Solo chat, live** | single-player × live × chat | `[provider]` filled, `make dev`. Real suggestions while you type both sides. |
| **Solo voice, live** | single-player × live × voice | Start a browser-microphone voice call on the standalone presenter; the voice composer mounts a latched three-position switch — **Caller | Muted | Agent** — routing your one mic to whichever participant you select (the center mutes all). This is the mic switcher (`PresenterVoiceComposer`). |
| **Solo + deterministic assists** | single-player × cues × chat or voice | Same as solo chat/voice, then flip the CueService watermark on and pick a bundle. A few turns of fake conversation makes cards pop on cue. This is the normal way cues are used. |

### Two humans

| Situation | Grid | Configuration |
|---|---|---|
| **Second-browser caller** | paired × live × chat or voice | `[paired] enabled`, `seating = "paired"`. The caller joins `/join.html` from a second browser; the agent sits the console. |
| **Phone-in** | telephony × live × voice | `[presenter]` + `[telephony]` enabled, `transport = "chooser"`, `CONSOLE_TWILIO_*` set. The customer calls a real number; the agent picks up in the portal. Fails closed without Twilio credentials. |

### Deterministic assist showcase

| Situation | Grid | Configuration |
|---|---|---|
| **Cue-driven live** | any seating × cues × any | The CueService is always wired and off by default; the footer watermark activates it at runtime and selects the bundle. Bundles are build fixtures: one authored `*.yaml` per story in `<build>/live-companion/cue-bundles/` (`_`-prefixed files skipped), selected by `[cues] library` like `[replay] library`; `[cues] default_bundle` picks the boot bundle, unset falls back to the package's bundled examples. When on, upstream suggestions are suppressed at the ingress fence and single-word triggers fire canonical events to both the React cockpit and the UI module. |
| **Replay** | — × replay × — | `make replay` (standalone, :8182). No live leg; the pack drives transcript and module on one cursor. The canned-assist story with zero live risk. |

### Hosted and automated

| Situation | Grid | Configuration |
|---|---|---|
| **Leave-behind** | paired or telephony × live × any | Start from `configs/leave-behind.example.toml`: `[paired]`, `[uim]`, hosted `CONSOLE_SESSION_SIGNING_KEY`, `[storage] mode = "firestore"`, `provider_pull` subscriptions, telephony if a number is wanted. One worker, one instance — memory-adjacent limits still apply to call fan-out. |
| **Headless / automated** | single-player × synthetic × chat | `make offline` plus Playwright. See gaps: the repo does not yet carry the stable-selector substrate or per-situation verify scripts. |

## Operator Backplane Modality Presets & Journey Readiness Matrix

While `console.config.toml` sets the boot defaults, the **Operator Backplane** (`/join.html?view=backplane`) exposes **6 canonical Modality Presets** persisted server-side via `GET / PUT /api/v1/backplane/runtime-profile` (`DocumentBackend` document `"runtime_profile/active"`). Applying a preset dynamically updates `/api/v1/surface/metas` and server-stamped `<meta name="gecx:*">` tags across all connected participant browsers without redeploying the container:

| Preset ID | Label | Target Journeys | Surface & Auth Composition |
|---|---|---|---|
| `replay_showcase` | **Zero-Risk Pitch (Replay / Guided)** | `replay_cockpit` | `seating="single-player"`, `composers="agent-only"`, `assist_view="uim"`, `cue_mode="replay"`, `auth_mode="open"` |
| `solo_chat_live` | **Solo Presenter — 2-Way Chat** | `desktop_text` | `seating="single-player"`, `composers="both"`, `assist_view="uim"`, `cue_mode="cues"`, `auth_mode="open"` |
| `solo_voice_dual_mic` | **Solo Presenter — 2-Mic Voice** | `desktop_voice` | `seating="single-player"`, `transport="browser"`, `composers="none"`, `assist_view="uim"`, `cue_mode="live"`, `auth_mode="open"` |
| `paired_co_sell` | **2-Browser Live Role-Play** | `paired_text`, `paired_voice` | `seating="paired"`, `transport="chooser"`, `composers="both"`, `assist_view="uim"`, `cue_mode="cues"`, `auth_mode="iap"` |
| `customer_tenant_pilot` | **Customer Tenant Leave-Behind (Invite-RBAC)** | `paired_text`, `paired_voice` | `seating="paired"`, `transport="chooser"`, `composers="both"`, `assist_view="uim"`, `cue_mode="live"`, `auth_mode="invite_rbac"` |
| `twilio_phone_desk` | **Twilio Phone-In Desk (Direct & VA Handoff)** | `phone_direct_agent`, `phone_va_first` | `seating="telephony"`, `transport="phone"`, `composers="agent-only"`, `assist_view="uim"`, `cue_mode="live"`, `auth_mode="iap"` |

### 6-Journey Readiness Matrix (`POST /api/v1/backplane/journeys/readiness`)

The Backplane evaluates end-to-end readiness (`READY` / `DEGRADED` / `BLOCKED`) for all 6 journeys (`desktop_text`, `desktop_voice`, `paired_text`, `paired_voice`, `phone_direct_agent`, `phone_va_first`, `replay_cockpit`) by composing:
1. **Surface compatibility** (`surface_seating`, `surface_transport`, `surface_composers`) against the active runtime profile.
2. **Infrastructure & telephony checks** (`gateway_reachable`, `paired_enabled`, `voice_enabled`, `telephony_enabled`, `twilio_credentials`, `twilio_va_handoff`).
3. **Agent Assist `A1`–`A10` diagnostic checks** (`A1`–`A3` text lifecycle, `A4`–`A6` Companion stream/ask/tools, `A7`–`A8` advisory, `A9`–`A10` audio ingress).
4. **Tenant isolation (`tenant_isolation`)** when `auth_mode == "invite_rbac"` (`AA_DEMO_TENANT` or active non-expired `/invite/<token>` links + `CONSOLE_SESSION_SIGNING_KEY`).

## End-to-End Verification

- **`verify/verify_modalities_matrix.py`**: Drives two independent Chromium contexts (`operator_ctx` and `participant_ctx`) through all 6 Modality Presets, verifying dynamic `<meta name="gecx:*">` propagation, 6-journey `READY` / `BLOCKED` status badges, and `/invite/<token>` caller seat confinement (`403 Forbidden` on `/api/v1/backplane/presets`).
- **`verify/verify_localhost_console.py`**: Exercises the 7 core console, voice, paired room, and Backplane `A1`–`A10` + `People & Invites` workflows.
- **`verify/surface_permutations.py`** and **`verify/replay_uim.py`**: Exercise mount-time surface permutations and standalone `companion-replay` UIM playback.
