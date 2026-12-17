# Backplane journey presets, JourneyReadinessMatrix parity, and modality matrix verification

**Status:** complete · **Owner:** Bobby · **From:** [Demo configurations](../../docs/guides/demo-configurations.md)

---

## Definition of done

- **Kind of work:** Gateway Backplane runtime profile & journey readiness evaluator (`middleware/gateway/src/companion_gateway/backplane/` synced with `gecx-demo-console/backend/backplane/{readiness_models,journey_needs,journey_readiness,module_presets}.py`), dynamic HTML `<meta name="gecx:*">` stamping (`middleware/gateway/src/companion_gateway/surface.py`), `BackplaneView` Modality Presets & `JourneyReadinessMatrix` UI (`frontend/src/hosts/paired/BackplaneView.tsx`), and end-to-end Playwright modality matrix verifier (`verify/verify_modalities_matrix.py`)
- **Moves:** "Customer Tenant Identity Gate, Email Attribution, Role-Play Invite Links & External Hygiene Gate" in [deliverable/scope.md](../deliverable/scope.md#outcome)
- **Checks:** `make check LANES="repo gateway frontend"`. Runtime stage: local — boots by hand with `make dev`
- **Proof types the rows may claim:** Code
- **Not verified here:** Live Twilio PSTN carrier call-in (verified on demand when Twilio credentials are configured)
- **Verify scripts:** `verify/verify_modalities_matrix.py` (drives `Backplane` through all demo and leave-behind modality presets end-to-end in Chromium)

---

## Summary

Bridges the remaining architectural gap between `gecx-demo-console` and `agent-assist-demo-console` without introducing drift. `gecx-demo-console/backend/backplane/` already defines per-journey readiness evaluation (`readiness_models.py`, `journey_needs.py`, `journey_readiness.py`, and `JourneyReadinessMatrix.tsx`) and 1-click presets (`module_presets.py`), whereas `agent-assist-demo-console` currently only ported `companion_binding.py`, `assist_lookups.py`, and raw `assist_checks.py` (`A1`–`A10`), and its `BackplaneView.tsx` saves surface toggles (`seating`, `transport`, `composers`, `renderer`) only to the single browser tab's `localStorage`. Conversely, `agent-assist-demo-console` owns the 2-browser paired waiting room (`paired_text`, `paired_voice` via `/join.html`), the non-Google-email Customer Tenant Invite-Link & RBAC gate (`access/tenant.py`), and the Post-Call Gemini QA Judge (`judge/`).

This spec unifies both sides:
1. **Shared `JourneyType` & `JourneyReadinessMatrix` Contract**: Ports `readiness_models.py`, `journey_needs.py`, and `journey_readiness.py` from `gecx-demo-console/backend/backplane/`, adding the two 2-browser leave-behind journeys (`paired_text`, `paired_voice`) alongside `desktop_text`, `desktop_voice`, `phone_direct_agent`, `phone_va_first`, and `replay_cockpit`.
2. **Server-Persisted Modality Presets (`/api/v1/backplane/runtime-profile`)**: Replaces browser-local `localStorage`-only surface saving in `BackplaneView.tsx` with 1-click **Modality Presets** persisted on the gateway (`DocumentBackend`, with optimistic `version` matching `WorkspaceRecord` in `gecx-demo-console`) so `surface.py` dynamically stamps the active `gecx:*` `<meta>` tags for every browser (including invited callers joining `/join.html`).
3. **End-to-End Modality Matrix Verification (`verify/verify_modalities_matrix.py`)**: Switches `Backplane` through each modality preset and proves in Chromium that every configuration boots, enforces its login/seat rules, and runs a complete conversation turn-by-turn.

**Why now:** Once `Backplane` can switch the console across every supported demo and leave-behind modality on the server and verify each journey's readiness (`JourneyReadinessMatrix`), `agent-assist-demo-console` is feature-complete as our standalone AA leave-behind kit and the three legacy AA repos (`aa-companion-voice-pilot`, `agent-assist-uim-console`, `agent-assist-companion-demo`) can be permanently archived.

---

## Assumptions

1. **What `gecx-demo-console` already owns (verified in code 2026-10-07)** — `gecx-demo-console/backend/backplane/` already implements `readiness_models.py` (`JourneyType`, `ReadinessCheck`, `JourneyReadiness`, `JourneyReadinessCache`), `journey_needs.py` (`TEXT = ("A1", "A2", "A3")`, `COMPANION = ("A4", "A5", "A6")`, `AUDIO = ("A9", "A10")`, `ADVISORY = ("A7", "A8")`), `journey_readiness.py` (`evaluate_journey_readiness`), and `module_presets.py` (`MODULE_PRESETS`). Adopting these exact models and check-grouping rules prevents drift between the two repositories.
2. **What `agent-assist-demo-console` uniquely owns (verified in code 2026-10-07)** — `agent-assist-demo-console` owns the 2-browser paired room (`RoomPreview.tsx` + `PairedCallExperience.tsx`), the 7-day HMAC `/invite/<token>` + `caller | agent | admin` RBAC gate (`access/tenant.py`), and the post-call Gemini QA Judge (`judge/`). Per Bobby's decision (2026-10-07), `tenant.py` stays exclusively in `agent-assist-demo-console` as the customer leave-behind identity layer.
3. **Dynamic HTML `<meta name="gecx:*">` stamping (`surface.py`)** — `companion-gateway` already stamps `gecx:composers`, `gecx:transport`, `gecx:seating`, and `gecx:companion-ui` per HTTP request with `Cache-Control: no-cache`. Reading the active `RuntimeProfileRecord` from `DocumentBackend` inside `surface_metas()` allows server-side Backplane changes to take effect immediately across all browsers without rebuilding or editing `console.config.toml`.

---

## Requirements

- `80-backplane-server-persisted-modality-presets` — [requirements › Customer tenant identity gate, email attribution, and public hygiene](../deliverable/requirements.md#customer-tenant-identity-gate-email-attribution-and-public-hygiene)
- `81-journey-readiness-matrix-parity` — [requirements › Customer tenant identity gate, email attribution, and public hygiene](../deliverable/requirements.md#customer-tenant-identity-gate-email-attribution-and-public-hygiene)
- `82-end-to-end-modality-matrix-verification` — [requirements › Customer tenant identity gate, email attribution, and public hygiene](../deliverable/requirements.md#customer-tenant-identity-gate-email-attribution-and-public-hygiene)

### Not in this change

- **Multi-workspace `/workspaces` and `/studio` authoring UI** — remains exclusively in `gecx-demo-console`. `agent-assist-demo-console` stays a single-tenant console whose single active runtime profile is configured in `BackplaneView`.

---

## Architecture and data flow

### 1. Cross-Repo Alignment Map (`gecx-demo-console` ↔ `agent-assist-demo-console`)

| Capability / Module | `gecx-demo-console` (`backend/backplane/`) | `agent-assist-demo-console` (`companion_gateway/backplane/`) | Alignment Strategy |
|---|---|---|---|
| Companion & Profile auto-discovery | `companion_binding.py`, `assist_lookups.py` | `companion_binding.py`, `assist_lookups.py` | **Already identical** (ported in PR #49) |
| Agent Assist checks `A1`–`A10` | `assist_checks.py` | `assist_checks.py` | **Already identical** (ported in PR #49) |
| Journey-scoped readiness (`JourneyReadinessMatrix`) | `readiness_models.py`, `journey_needs.py`, `journey_readiness.py` (`desktop_text`, `desktop_voice`, `phone_direct_agent`, `phone_va_first`, `replay_cockpit`) | Currently flat `A1`–`A10` list only | **Port `readiness_models.py`, `journey_needs.py`, and `journey_readiness.py`** into `companion_gateway/backplane/`, adding `paired_text` (`TEXT`) and `paired_voice` (`TEXT + AUDIO`) |
| 1-Click Modality / Preset Switcher | `module_presets.py` + `WorkspaceConfig` (`expected_version`) | Currently browser `localStorage` only (`storeSurfaceFlag`) | **Add server-persisted `RuntimeProfileRecord` (`expected_version`) + `MODALITY_PRESETS`** so `surface.py` stamps `gecx:*` metas for all browsers |
| Non-Google-Email Invite Gate & RBAC | `identity.py` (`StaticIdentityProvider`) | `access/tenant.py` + `backplane/identity.py` (`TenantCookieIdentityProvider`, 7-day HMAC `/invite/<token>`, `caller < agent < admin`) | Built on `gecx-demo-console`'s `OperatorIdentity` / `IdentityProvider` seam so `gecx-demo-console` can adopt it for `[Leave-Behind]` workspaces with zero rework |

### 2. The 6 Canonical Demo & Leave-Behind Modality Presets (`MODALITY_PRESETS`)

Each preset in `companion_gateway/backplane/presets.py` maps a human-readable engagement archetype to a deterministic `RuntimeProfileRecord` and its corresponding `JourneyType` readiness check:

| Preset ID | Label | `JourneyType` (Readiness) | `seating` × `transport` × `composers` | `assist_source` & `companion_ui` | `auth_mode` & Features | Required Readiness Checks |
|---|---|---|---|---|---|---|
| `replay_showcase` | **1. Zero-Risk Pitch (`Replay / Guided`)** | `replay_cockpit` | `single-player` × `browser` × `agent-only` | `replay` · `uim` (or `react`) | `open` | `replay_enabled`, `replay_library` |
| `solo_chat_live` | **2. Solo Presenter — 2-Way Chat** | `desktop_text` | `single-player` × `browser` × `both` | `live` (or `cues`) · `uim` | `open` · `warm_handoff` optional | `A1`–`A3` (`TEXT`), `A4`–`A6` (`COMPANION` if bound), `A7`–`A8` (advisory) |
| `solo_voice_dual_mic` | **3. Solo Presenter — 2-Mic Voice (`Caller \| Muted \| Agent`)** | `desktop_voice` | `single-player` × `browser` × `none` | `live` (or `cues`) · `uim` | `open` · 1-mic crossfader | `A1`–`A3` (`TEXT`), `A4`–`A6` (`COMPANION`), `A9`–`A10` (`AUDIO`) |
| `paired_co_sell` | **4. 2-Browser Live Role-Play (`Co-Sell / Internal`)** | `paired_text` / `paired_voice` | `paired` × `chooser` × `agent-only` | `live` · `uim` | `open` (IAP) · Waiting room + `CallerCharacterPicker` | `paired_enabled`, `A1`–`A6` (+ `A9`–`A10` when voice) |
| `customer_tenant_pilot` | **5. Customer Tenant Leave-Behind (`Invite-RBAC`)** | `paired_text` / `paired_voice` | `paired` × `chooser` × `agent-only` | `live` · `uim` | **`invite_rbac`** (`/invite/<token>`, `caller < agent < admin`) · `qa_judge = true` | `paired_enabled`, `tenant_isolation`, `A1`–`A6` (+ `A9`–`A10` when voice) |
| `twilio_phone_desk` | **6. Twilio Phone-In Desk (`Direct or VA Warm Handoff`)** | `phone_direct_agent` / `phone_va_first` | `telephony` × `chooser` × `none` | `live` · `uim` | `open` or `invite_rbac` · `warm_handoff = true` | `twilio_configured`, `C1` (when `phone_va_first`), `A1`–`A6`, `A9`–`A10` |

### 3. Schemas

#### `RuntimeProfileRecord` (`middleware/gateway/src/companion_gateway/backplane/runtime_profile.py`)

```python
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field

PresetId = Literal[
    "replay_showcase",
    "solo_chat_live",
    "solo_voice_dual_mic",
    "paired_co_sell",
    "customer_tenant_pilot",
    "twilio_phone_desk",
    "custom",
]

class RuntimeProfileRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: int = Field(default=1, ge=1)
    preset_id: PresetId = "paired_co_sell"
    active_brand: Literal["default", "cymbal-bank", "cymbal-mobile", "cymbal-direct"] = "default"
    seating: Literal["single-player", "paired", "telephony"] = "paired"
    transport: Literal["browser", "chooser"] = "chooser"
    composers: Literal["both", "agent-only", "none"] = "both"
    companion_ui: Literal["uim", "react"] = "uim"
    assist_source: Literal["live", "cues", "synthetic", "replay"] = "live"
    auth_mode: Literal["open", "invite_rbac"] = "open"
    warm_handoff_enabled: bool = False
    qa_judge_enabled: bool = True
    companion_agent_name: str = ""
    conversation_profile: str = ""
```

#### Shared `JourneyType` & `assist_needs` (`middleware/gateway/src/companion_gateway/backplane/journey_needs.py`)

```python
from typing import Literal

JourneyType = Literal[
    "desktop_text",
    "desktop_voice",
    "paired_text",
    "paired_voice",
    "phone_direct_agent",
    "phone_va_first",
    "replay_cockpit",
]

TEXT = ("A1", "A2", "A3")
COMPANION = ("A4", "A5", "A6")
AUDIO = ("A9", "A10")
ADVISORY = ("A7", "A8")

REQUIRED: dict[JourneyType, tuple[str, ...]] = {
    "desktop_text": TEXT,
    "desktop_voice": (*TEXT, *AUDIO),
    "paired_text": TEXT,
    "paired_voice": (*TEXT, *AUDIO),
    "phone_direct_agent": (*TEXT, *AUDIO),
    "phone_va_first": (*TEXT, *AUDIO),
}
```

### 4. Endpoints

| Endpoint | Method | Request | Response | What it does |
|---|---|---|---|---|
| `/api/v1/backplane/presets` | `GET` | — | `{presets: list[ModalityPreset]}` | Returns the 6 canonical demo & leave-behind modality presets |
| `/api/v1/backplane/runtime-profile` | `GET` | — | `RuntimeProfileRecord` | Returns the active server-persisted runtime profile (`version`, `preset_id`, surface flags, `auth_mode`, `active_brand`, and provider binding) |
| `/api/v1/backplane/runtime-profile` | `PUT` | `RuntimeProfileUpdateRequest` (`expected_version`) | `RuntimeProfileRecord` (`200`) or `409 Conflict` on stale version | (`admin` when tenant RBAC active) Applies a preset or custom knob override in `DocumentBackend` (`runtime_profile/active`), updating dynamic `<meta name="gecx:*">` stamping for all connected browsers |
| `/api/v1/backplane/journeys/readiness` | `GET` | `?journey=<JourneyType>` (optional) | `{version: int, journeys: list[JourneyReadiness]}` | Returns cached/stale per-journey readiness (`ready \| blocked \| unverified \| stale \| unchecked`) |
| `/api/v1/backplane/journeys/readiness` | `POST` | `{journey: JourneyType, expected_version: int, check_providers: bool}` | `JourneyReadiness` | Evaluates configuration checks + `A1`–`A10` (and `C1` for `phone_va_first`) for the specified journey |

---

## Invariants

1. **Zero schema drift with `gecx-demo-console` readiness models** — `ReadinessCheck`, `JourneyReadiness`, `CheckState`, `CheckStatus`, and `assist_needs` in `companion_gateway/backplane/` keep the exact field names and status semantics of `gecx-demo-console/backend/backplane/{readiness_models,journey_needs,journey_readiness}.py`.
2. **Server-owned surface truth across browsers** — When an operator saves a preset or surface flag in `BackplaneView`, `PUT /api/v1/backplane/runtime-profile` updates the gateway's active `RuntimeProfileRecord` so `surface.py` stamps the updated `gecx:*` meta tags on every subsequent HTML load (including a second browser opening `/join.html` or `/invite/<token>`).
3. **`AA_DEMO_TENANT` environment lock cannot be downgraded via UI** — When the deployment starts with `AA_DEMO_TENANT` set in the environment, `auth_mode` is locked to `"invite_rbac"` and cannot be switched to `"open"` via `PUT /api/v1/backplane/runtime-profile`.

---

## Verification

| Req | Design mapping | Check |
|---|---|---|
| `80-backplane-server-persisted-modality-presets` | `middleware/gateway/src/companion_gateway/backplane/runtime_profile.py`, `middleware/gateway/src/companion_gateway/surface.py`, `frontend/src/hosts/paired/BackplaneView.tsx` | `uv run --directory middleware/gateway pytest tests/test_backplane_runtime_profile.py` and `npm --prefix frontend test -- src/hosts/paired/RoomPreview.test.tsx` |
| `81-journey-readiness-matrix-parity` | `middleware/gateway/src/companion_gateway/backplane/journey_readiness.py`, `frontend/src/hosts/paired/BackplaneView.tsx` | `uv run --directory middleware/gateway pytest tests/test_companion_binding_and_readiness.py` |
| `82-end-to-end-modality-matrix-verification` | `verify/verify_modalities_matrix.py` | `uv run --project middleware/gateway --with playwright python3 verify/verify_modalities_matrix.py` |

Run before candidate review:

```bash
make check LANES="repo gateway frontend"
```

### Deviations

| Assumption or design point | What turned out true | What was done | Disposition |
|---|---|---|---|

---

## Open questions

1. **Scope promotion (`later` $\to$ `v1`)**: Should we promote rows `80`–`82` from `later` to `v1` and build them now in `agent-assist-demo-console` before shelving this repo?
2. **Porting `access/tenant.py` (`7-day HMAC /invite/<token>`) back to `gecx-demo-console`**: Do we want to keep non-Google-email invite-link RBAC exclusively in `agent-assist-demo-console` (since it is the dedicated customer leave-behind repo), or also wire `TenantCookieIdentityProvider` into `gecx-demo-console/backend/backplane/identity.py` for `[Leave-Behind]` workspaces hosted on `gecx-demo-console`?
3. **Quarantining superseded AA repos**: Ready to move `aa-companion-voice-pilot`, `agent-assist-uim-console`, and `agent-assist-companion-demo` from `work/demo-kits/` into `work/work-quarantine/`?
