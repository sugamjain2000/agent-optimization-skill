# Customer tenant identity gate, email attribution, Backplane roster, and public hygiene

**Status:** complete · **Owner:** Bobby · **From:** [single-room customer leave-behind](../roadmap/single-room-customer-leave-behind.md)

---

## Definition of done

- **Kind of work:** Gateway tenant identity, RBAC & email attribution (`middleware/gateway/src/companion_gateway/access/`), Backplane Companion binding & `A1`–`A10` readiness diagnostics (`middleware/gateway/src/companion_gateway/backplane/` ported from `gecx-demo-console/backend/backplane/{identity,companion_binding,assist_lookups,assist_checks}.py`), `CompletedCallBundle` user attribution (`middleware/gateway/src/companion_gateway/judge/`), Backplane `People & Invites` + `Companion Binding & Readiness` (`frontend/src/hosts/paired/BackplaneView.tsx`), Agent-seat `Invite a Caller` (`frontend/src/hosts/paired/RoomPreview.tsx`), and 3-layer public repo hygiene gate (`repo-tooling/checks/check_public_hygiene.py`)
- **Moves:** "Customer Tenant Identity Gate, Email Attribution, Role-Play Invite Links & External Hygiene Gate" and "Public hygiene verification passes with zero internal corp identifiers or credentials" in [deliverable/scope.md](../deliverable/scope.md#outcome)
- **Checks:** `make check LANES="repo gateway frontend"`. Runtime stage: local — boots by hand with `make dev`
- **Proof types the rows may claim:** Code
- **Not verified here:** Live Cloud Run IAP header injection in a customer GCP project (verified on demand after deployment)
- **Verify scripts:** `verify/verify_localhost_console.py` (extended for invite-link login, Backplane roster + readiness, and caller-locked invite view)

---

## Summary

Solves the core customer leave-behind identity and attribution gap encountered in `aa-companion-pilot`: customer stakeholders rarely have `@google.com` or Google Workspace accounts, yet shared passcodes provide zero user attribution and zero role separation between admins, agents, and callers. Built on the `OperatorIdentity` / `IdentityProvider` seam from `gecx-demo-console/backend/backplane/identity.py`, when tenant auth is enabled (`AA_DEMO_TENANT=<slug>`), the gateway enforces fail-closed isolation against shared Google internal projects/buckets and requires an authenticated user identity (`email` + `role: "caller" | "agent" | "admin"`) before granting a room session. Users authenticate without needing Google OAuth via **revocable 7-day HMAC-SHA256 personal invite links** (`/invite/<token>`), a one-time `TENANT_BOOTSTRAP_CODE` for initial `TENANT_ADMINS`, or Cloud IAP (`x-goog-iap-jwt-assertion`) when available. Rather than adding a separate `/admin` app or a second 6-character room-code system (`roleplay.py`), roster management lives as a **`People & Invites` tab inside `BackplaneView.tsx`** (visible only to `admin`s), alongside **Companion & Conversation Profile binding auto-discovery + `A1`–`A10` readiness checks** ported from `gecx-demo-console` (`companion_binding.py`, `assist_lookups.py`, `assist_checks.py`, `CompanionBindingFields.tsx`). The existing paired Agent waiting room in `RoomPreview.tsx` gains a one-click **"Invite a Caller"** action that mints a caller-scoped invite link locking the recipient to the Caller seat (`CallerCharacterPicker`) with full `caller_email` and `agent_email` attribution persisted into `SessionRecord` and `CompletedCallBundle` (`calls/{call_id}`). Finally, `repo-tooling/checks/check_public_hygiene.py` blocks internal GCP resource IDs, LDAPs, and corp URLs from git-tracked files.

**Why now:** Without email-bound invite links and role enforcement, customer leave-behind deployments with non-Google emails either block customer users at login or fall back to anonymous shared passcodes with no call attribution and unrestricted access to operator controls.

---

## Assumptions

1. **Customers do not have Google accounts** — Personal HMAC-SHA256 invite links (`/invite/<token>`) must authenticate `email` + `role` directly into an `HttpOnly` signed identity cookie without redirecting through Google OAuth.
2. **Existing one-room paired architecture (`RoomPreview.tsx`)** — `agent-assist-demo-console` already provides the two-seat Caller/Agent waiting room and `CallerCharacterPicker` scenario briefs; caller invite links should bind directly into this room rather than introducing a parallel `roleplay.py` 6-character room registry.
3. **Reuse from `gecx-demo-console/backend/backplane/`** — `OperatorIdentity` (`identity.py`), Companion/Profile auto-discovery (`companion_binding.py`, `assist_lookups.py`), and `A1`–`A10` readiness checks (`assist_checks.py`, `CompanionBindingFields.tsx`) are already hardened in `gecx-demo-console` and are ported directly rather than rewritten.
4. **Provisioning stays in `companion-sdk`** — Companion agent and workflow provisioning is owned by the `companion` CLI (`companion-sdk`), so this repository does not maintain a duplicate standalone `apply.py` script.

---

## Requirements

- `67-customer-tenant-isolation-and-rbac` — [requirements › Customer tenant identity gate, email attribution, and public hygiene](../deliverable/requirements.md#customer-tenant-identity-gate-email-attribution-and-public-hygiene)
- `68-tenant-invite-links-iap-and-bootstrap-auth` — [requirements › Customer tenant identity gate, email attribution, and public hygiene](../deliverable/requirements.md#customer-tenant-identity-gate-email-attribution-and-public-hygiene)
- `69-session-and-call-archive-email-attribution` — [requirements › Customer tenant identity gate, email attribution, and public hygiene](../deliverable/requirements.md#customer-tenant-identity-gate-email-attribution-and-public-hygiene)
- `70-backplane-roster-and-caller-invite-flow` — [requirements › Customer tenant identity gate, email attribution, and public hygiene](../deliverable/requirements.md#customer-tenant-identity-gate-email-attribution-and-public-hygiene)
- `71-public-hygiene-three-layer-gate` — [requirements › Customer tenant identity gate, email attribution, and public hygiene](../deliverable/requirements.md#customer-tenant-identity-gate-email-attribution-and-public-hygiene)
- `79-backplane-companion-binding-and-readiness` — [requirements › Customer tenant identity gate, email attribution, and public hygiene](../deliverable/requirements.md#customer-tenant-identity-gate-email-attribution-and-public-hygiene)

### Not in this change

- **Parallel 6-character room-code registry (`roleplay.py`)** — unnecessary because `RoomPreview.tsx` and `access/` already manage the paired Caller/Agent room and `CallerCharacterPicker` briefs; two-person role-play uses the same HMAC invite link mechanism (`role="caller"`).
- **Standalone `apply.py` provisioning script** — owned by `companion-sdk` (`companion` CLI) per [delegate-companion-authoring-and-telephony-to-sdk-and-portal.md](../roadmap/delegate-companion-authoring-and-telephony-to-sdk-and-portal.md).

---

## Architecture and data flow

### Components

```text
1. Admin Bootstrap / Login
   ├── Cloud IAP header (x-goog-iap-jwt-assertion) ──┐
   ├── POST /api/v1/tenant/bootstrap (email + code) ─┼──► IssuedIdentityCookie (__Host-companion_identity)
   └── GET /invite/{token} (7-day HMAC-SHA256) ──────┘      (email, role: caller|agent|admin, nonce)

2. RoomPreview.tsx & BackplaneView.tsx (Role-Gated Surface)
   ├── role == "admin"  ──► Sees "Backplane" button (Surface Setup | Call History & QA Judge | People & Invites)
   ├── role == "agent"  ──► Can join Agent or Caller seat; in Agent waiting room can click "Invite a Caller"
   └── role == "caller" ──► Locked to Caller seat + CallerCharacterPicker brief; no Agent seat or Backplane access

3. End-to-End Email Attribution
   IssuedIdentityCookie (email, role)
     └──► SessionRecord (user_email, tenant_role)
            └──► CallRecord (caller_email, agent_email)
                   └──► CompletedCallBundle (calls/{call_id}: caller_email, agent_email shown in Backplane QA Judge)
```

### Schemas

#### Tenant Roster, Identity & Attribution Models (`middleware/gateway/src/companion_gateway/access/tenant.py`)

```python
from typing import Literal
from pydantic import BaseModel, Field

TenantRole = Literal["caller", "agent", "admin"]
ROLE_RANK: dict[TenantRole, int] = {"caller": 1, "agent": 2, "admin": 3}

FORBIDDEN_INTERNAL_PROJECTS: frozenset[str] = frozenset({
    "gecx-champions",
    "gecx-gtm-sales",
    "agent-assist-console-demo",
    "gbot-experimentation",
    "nextgen-sandbox",
    "google.com:nextgen-sandbox",
})

class TenantPerson(BaseModel):
    email: str
    role: TenantRole
    added_by: str
    added_at: str
    invite_nonce: str = Field(min_length=16)

class TenantRosterState(BaseModel):
    tenant_id: str
    tenant_name: str
    default_domain_role: Literal["none", "caller", "agent"] = "none"
    people: dict[str, TenantPerson] = Field(default_factory=dict)

class AuthenticatedTenantUser(BaseModel):
    email: str
    role: TenantRole
    auth_source: Literal["invite", "bootstrap", "iap", "local_dev"]
```

#### Attribution Fields on `SessionRecord` and `CompletedCallBundle`

- `SessionRecord` (`middleware/gateway/src/companion_gateway/access/models.py`):
  - `user_email: str | None = None`
  - `tenant_role: TenantRole | None = None`
- `CompletedCallBundle` (`middleware/gateway/src/companion_gateway/judge/models.py`):
  - `agent_email: str | None = None`
  - `caller_email: str | None = None`

### Endpoints

| Endpoint | Method | Request | Response | What it does |
|---|---|---|---|---|
| `/api/v1/tenant/status` | `GET` | Identity cookie or `x-goog-iap-jwt-assertion` | `{tenant_mode: bool, tenant_id: str, tenant_name: str, user: AuthenticatedTenantUser \| null}` | Returns active tenant mode and the current user's email and role (`caller`, `agent`, `admin`) |
| `/api/v1/tenant/bootstrap` | `POST` | `{email: str, code: str}` | `200 OK` + sets `__Host-companion_identity` cookie | Verifies `email` in `TENANT_ADMINS` and `code` against `TENANT_BOOTSTRAP_CODE` via `hmac.compare_digest`, seeds admin in roster (`DocumentBackend`), and issues an `admin` identity cookie |
| `/invite/{token}` | `GET` | URL path `token` (`payload_b64.hmac_sig`) | `302 Found` -> `/join.html?seat=caller` (`caller`) or `/join.html` (`agent`/`admin`) + sets `__Host-companion_identity` (`secure=True`) and `companion_identity` cookies | Verifies 7-day HMAC-SHA256 invite token and `invite_nonce` in roster, issues identity cookies (`email`, `role`), and redirects to the paired waiting room |
| `/api/v1/tenant/people` | `GET` | `admin` identity | `TenantRosterState` | Lists the tenant roster (`DocumentBackend`: memory or Firestore `tenant_roster/{tenant_id}`) |
| `/api/v1/tenant/people` | `POST` | `{action: "upsert" \| "remove" \| "rotate_nonce", email: str, role?: TenantRole}` | `{roster: TenantRosterState, invite_url?: str}` | (`admin` only, except `agent` may mint a `"caller"` invite via `/api/v1/tenant/caller-invite`) Adds/updates/removes a user or rotates their `invite_nonce` to revoke prior links, returning their signed 7-day `/invite/<token>` URL |
| `/api/v1/tenant/caller-invite` | `POST` | `{email: str, character_id?: str}` | `{invite_url: str, expires_at: str}` | Allows an authenticated `agent` or `admin` in the waiting room to mint a caller-only (`role="caller"`) invite link for a colleague or customer stakeholder |
| `/api/v1/backplane/companion-binding/resolve` | `POST` | `{companion_agent_name?: str, conversation_profile?: str}` | `CompanionBindingResolution` | Ported from `gecx-demo-console/backend/backplane/companion_binding.py`: auto-discovers the matching `conversationProfile` or `companionAgent` resource from Dialogflow |
| `/api/v1/backplane/readiness` | `POST` | `{companion_agent_name?: str, conversation_profile?: str}` | `{checks: list[ReadinessCheckResult]}` | Ported from `gecx-demo-console/backend/backplane/assist_checks.py`: runs `A1`–`A10` Agent Assist & Companion readiness diagnostics |

### Errors

| Condition | Status | Body |
|---|---|---|
| Forbidden internal GCP project/bucket configured while `AA_DEMO_TENANT` is active | `500` (startup refusal) | `{"code": "TENANT_ISOLATION_VIOLATION", "violations": [...]}` |
| Unauthenticated request to `/api/v1/sessions` when `AA_DEMO_TENANT` is active | `401` | `{"code": "TENANT_AUTH_REQUIRED"}` |
| Insufficient RBAC rank (e.g. `caller` attempting `POST /api/v1/sessions` with `role="agent"`, or non-`admin` accessing `/api/v1/tenant/people` or `/api/v1/call-archives`) | `403` | `{"code": "TENANT_ROLE_FORBIDDEN"}` |
| Expired, tampered, or nonce-revoked invite token | `401` | `{"code": "TENANT_INVITE_INVALID"}` |

---

## Invariants

1. **Tenant isolation fails closed** — When `AA_DEMO_TENANT` is set (and `AA_DEMO_TENANT_ALLOW_INTERNAL != "1"`), any reference to `FORBIDDEN_INTERNAL_PROJECTS` in `console.config.toml` or environment variables aborts gateway startup.
2. **Caller role confinement** — A user authenticated with `role == "caller"` cannot claim the Agent seat (`POST /api/v1/sessions` with `role="agent"` returns `403`), cannot see the `Backplane` button in `RoomPreview.tsx`, and cannot access `/api/v1/call-archives` or `/api/v1/tenant/people`.
3. **Every session and call archive records user email** — When authenticated, `SessionRecord.user_email` and `CompletedCallBundle.{agent_email, caller_email}` are populated from the verified server-side identity cookie or IAP JWT, never from untrusted client request bodies.
4. **Zero internal leak in tracked files** — `repo-tooling/checks/check_public_hygiene.py` runs in `make check LANES=repo` and fails closed on any non-`cymbal-*` GCP resource ID in `projects/<id>/locations/...`, internal `.corp.google.com` URLs, or denylisted tokens.

---

## Verification

| Req | Design mapping | Check |
|---|---|---|
| `67-customer-tenant-isolation-and-rbac` | `middleware/gateway/src/companion_gateway/access/tenant.py` | `uv run --directory middleware/gateway pytest tests/test_tenant_isolation_and_rbac.py` |
| `68-tenant-invite-links-iap-and-bootstrap-auth` | `middleware/gateway/src/companion_gateway/access/tenant.py` | `uv run --directory middleware/gateway pytest tests/test_tenant_auth_and_invites.py` and `verify/verify_localhost_console.py` |
| `69-session-and-call-archive-email-attribution` | `middleware/gateway/src/companion_gateway/access/service.py`, `middleware/gateway/src/companion_gateway/judge/` | `uv run --directory middleware/gateway pytest tests/test_post_call_judge.py` |
| `70-backplane-roster-and-caller-invite-flow` | `frontend/src/hosts/paired/BackplaneView.tsx`, `frontend/src/hosts/paired/RoomPreview.tsx` | `npm --prefix frontend test -- src/hosts/paired/RoomPreview.test.tsx` and `verify/verify_localhost_console.py` |
| `71-public-hygiene-three-layer-gate` | `repo-tooling/checks/check_public_hygiene.py`, `repo-tooling/checks/check-repository.sh` | `make check LANES=repo` and `uv run --directory middleware/gateway pytest tests/test_public_hygiene.py` |
| `79-backplane-companion-binding-and-readiness` | `middleware/gateway/src/companion_gateway/backplane/`, `frontend/src/hosts/paired/BackplaneView.tsx` | `uv run --directory middleware/gateway pytest tests/test_companion_binding_and_readiness.py` and `verify/verify_localhost_console.py` |

Run before candidate review:

```bash
make check LANES="repo gateway frontend"
```

### Deviations

| Assumption or design point | What turned out true | What was done | Disposition |
|---|---|---|---|
| `GET /invite/{token}` redirect target (`/` vs `/join.html`) | In local Vite dev (`127.0.0.1:5173`), `/` serves the single-player presenter console (`index.html`) rather than the paired room (`join.html`), and Chromium rejects `__Host-` cookies without `Secure` | `GET /invite/{token}` redirects `caller` invites to `/join.html?seat=caller` and `agent`/`admin` invites to `/join.html`, sets `secure=True` on `__Host-companion_identity` alongside `companion_identity`, and proxies `/invite` in `frontend/vite.config.ts` | Resolved and verified in `verify/verify_localhost_console.py` |
