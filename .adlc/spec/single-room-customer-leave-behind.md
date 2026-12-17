# Single-room customer leave-behind

## Summary

Add a hosted, two-person experience to the standalone Agent Assist Demo
Console: one Caller joins from one browser profile, one Agent joins from
another, and both speak while the existing cockpit shows Agent Assist output.
There is one room, not the pilot's three-instance selection experience.

Keep the standalone presenter experience and full fixture catalog. This is an
additional host for the same cockpit and runtime, not a replacement product,
another repository, or a customer-specific fork.

Status: proposed connected-experience specification, 2026-08-28. The original
audit was documentation-only; the authorized frontend slice is described below.
Source/evidence and findings F1–F4 are in the
[extraction assessment](../roadmap/optum-leave-behind-extraction.md).
The [BFF specification](optum-companion-bff-extraction.md) owns provider/event/
media semantics; this specification owns entry, authority, paired lifecycle,
customer presentation, and hosting constraints.

## Scope

### Implemented frontend baseline

The preview baseline is checkpointed at `c3e2891`. Full connected implementation
is now authorized through the [runtime port](../work/full-agent-assist-port/RUN.md)
and the BFF spec's [big-rock graph](optum-companion-bff-extraction.md#big-rocks-and-task-graph).

The earlier frontend-only increment compared the shared frontend, then built an isolated
fixture-driven waiting room and caller character/scenario selector. This slice
does not implement or change BFF routes, cookies, tab leases, media, Kit
transport, provider configuration or cloud deployment. Repeat the source audit
after Optum testing before selecting a backend extraction candidate.

The preview lives at `/join.html` and in the existing visual catalog. It
borrows the current Optum separation: join a Caller/Agent seat first, then pick
a character and scenario inside the Caller workspace. The room is not a
character. Neutral local fixtures own names and scripts; they are presentation
only and do not select a provider profile. Open/improvised calls remain an
option. Show open/occupied/busy/unavailable/recovery and waiting/ready states;
make the preview label persistent and leave real-call controls disabled.
Keep the current standalone entrypoints and cockpit unchanged. Refresh resets
this isolated preview; real session recovery is deferred, not simulated as
working security.

This leave-behind targets desktop browsers; mobile layout/testing is out of
scope. The landing page introduces Agent Assist with short guidance, knowledge
and summary benefits before the Caller/Agent choices. Follow the global GECX
design guide. Keep one clear offline caveat, place fixture controls in a
collapsed disclosure, and keep developer implementation notes out of the
customer-facing copy.

### In

- A single waiting room with **Join as Caller** and **Join as Agent**, occupancy,
  ready/busy/disconnected states, and clear instructions for separate browsers.
- Explicit Agent availability and accept/decline; Caller starts an offer.
- Two live browser audio legs, refresh/reconnect, microphone error recovery,
  End, and browser-owned reset through the shared BFF.
- Optum's signed browser/session cookies, atomic seat claims, idempotency,
  tab controller lease/epoch, explicit takeover, stale-seat recovery, and
  media generation fencing.
- A customer-neutral caller page and the current Agent cockpit with hosted
  controls; no cockpit redesign or rebranding work.
- Standalone testing remains available without finding a second participant.
- Hosted safety: protected admission, bounded usage, isolated config/storage,
  honest fixture/live labels, and a deployment/recovery runbook.

### Out

- Multiple rooms, instance administration, contact-center routing/queues,
  user directory, supervisor desktop, or unattended public signup.
- Optum branding, member records, persona catalog, business tools, SOP content,
  customer configuration, quality board, judge, UAT forms, or engagement docs.
- A new generic pilot template or changes to Optum. Reusable fixes can be
  proposed upstream separately after review.
- Live service provisioning or deployment under this documentation task.

## Product modes and UI

Experience and provider source are separate decisions:

| Experience | Operator interaction | Provider source |
|---|---|---|
| Standalone | One authorized presenter controls both participant inputs and the existing cockpit | Fixture for complete feature exploration; Dialogflow for supported live capabilities |
| Paired | Caller page and Agent cockpit occupy two separately owned seats | Dialogflow for customer voice; fixture only as an explicitly labelled rehearsal |
| Catalog | Existing per-card/state fixture review | No billable provider connection |

The host selects a permitted experience; a browser cannot elevate its own
authority with a mode flag. Hosted customer admission must not implicitly grant
access to standalone presenter controls. A deployment may expose only paired
mode while the repository continues to support all three surfaces.

Proposed routes are `/join`, `/caller`, `/agent`, and `/console`. Preserve the
existing catalog and `/demo.html` fixture entrypoints during migration; an
entrypoint rename is not required to ship paired mode. A protected hosted
deployment may make `/join` its landing page.

- Caller: waiting/connecting/call state, microphone and speaker status, mute,
  End, optional neutral role-play brief, and an explicit text fallback when
  configured. No proactive guidance, companion answers, tool details, or Agent
  controls, including in network responses.
- Agent: current CRM/controls, transcript, proactive upper deck, and reactive
  companion workspace. Add room/call controls through host slots, not a second
  cockpit implementation. Voice hides participant text composers; chat enables
  only the Agent's composer.
- Standalone: preserve both participant composers and the agreed single-mic,
  mutually exclusive Speak as Caller / Speak as Agent controls.
- Rehearsal content and live output use the same typed rendering components,
  but fixture injection never enters a live call's event log.
- Footer and status report actual source and connection state. Never display
  “no live systems connected” during a Dialogflow call or imply that synthetic
  customer context means the provider itself is simulated.

## Architecture and data flow

```text
protected customer entry
  ├─ Caller browser ─ signed session + tab authority ─┐
  └─ Agent browser  ─ signed session + tab authority ─┤
                                                    ▼
                                      one room / one active call
                                      shared ownership + lifecycle
                                      memory default / Firestore opt-in
                                                    │
                                      shared BFF (specification 2)
                                      ├─ two participant audio streams
                                      ├─ role-filtered events
                                      └─ Dialogflow / Companion

protected standalone host ─ presenter authority ─ same runtime/capacity
```

Keep a single configured tenant and instance internally for the initial
extraction. The server permits only that binding; arbitrary URL/body slugs
cannot create another room or select another profile. Do not expose a tenant
or instance picker. This preserves Optum's tested transaction boundaries
without carrying its customer-shaped lobby or three-room configuration.

One active call maximum applies across paired and live standalone modes. A
standalone presenter reserves the room through explicit presenter authority,
not by manufacturing both paired cookies or bypassing ownership checks.
Fixture/catalog use does not reserve provider capacity.

### Components to adopt versus keep

| Source from pinned Optum | Proposed target | Adaptation |
|---|---|---|
| `backend/tenancy/{cookies,models,service,store,dependencies,routes}.py` | `middleware/relay/src/aa_companion_relay/access/` | Preserve ownership transactions and cookies; fixed room binding; remove customer schema dependencies. |
| `backend/routing/{models,routes,service,store}.py` | `middleware/relay/src/aa_companion_relay/runtime/` | Keep offers, lifecycle, capacity, generations, idempotency; provider work is specified separately. |
| `frontend/src/lobby/useInstanceEntry.ts` | `frontend/src/hosts/paired/useRoomEntry.ts` | One room, two actions; no persona/instance selector. |
| `frontend/src/session/` and `api/tenancy.ts` | `frontend/src/hosts/paired/session/` and typed host API | Keep restore/recover/lease/takeover/reset behavior, remove pilot-specific copy/routes. |
| `frontend/src/agent/AgentCockpit.tsx` and error-aware Kit actions | Existing `cockpit/CockpitGrid.tsx`, host adapter | Add optional controls/context/footer slots with current defaults; keep one grid and current cards. |
| Caller/media host orchestration | `frontend/src/hosts/paired/` plus reusable `frontend/src/media/` | Minimal caller shell; media implementation covered by BFF spec. |
| Current `hosts/{console,demo,catalog}/`, `cockpit/`, `baseline/`, `state/` | Keep | No whole-directory overwrite from Optum. Add paired fixture states to catalog. |

Names above are target ownership, not an instruction to refactor source
transactions into a new abstraction before they work. Extract with source
tests first, then remove customer-only paths under those tests.

### Session and call schemas

Retain the source camelCase wire shapes and bounds. Generate their TypeScript
definitions from the target OpenAPI contract; do not hand-maintain duplicates.
The implementation must check in the full reduced schemas. Key fields:

```ts
type Role = "caller" | "agent";
type CallState = "offering" | "connecting" | "active" | "reconnecting"
  | "expired" | "failed" | "complete";
type ControllerRequest = { controllerId: string; takeOver?: boolean };
type ControllerResponse = { epoch: number; leaseExpiresAt: string };
type SessionCreateRequest = {
  tenantSlug: string; instanceSlug: string; role: Role; controllerId: string;
};
type StartCallRequest = { modality: "voice" | "chat"; idempotencyKey: string };
```

`controllerId` is 8–128 characters; idempotency keys are 8–128 characters;
epoch and instance generation are positive integers. Session responses retain
role, fixed room binding/generation, runtime revision, active call ID,
controller ownership/expiry, and Agent presence where applicable. Room status
exposes occupancy, not participant identity or provider resources.

Preserve configured lease/expiry semantics first: controller lease 30 seconds,
client renewal every 15 seconds, and disconnected idle-seat release after the
source's seven-minute grace following controller expiry. Presence has its own
lease. These are distinct deadlines, not one timeout. An active call must be
reconciled/terminated before a seat can be recycled.

### Endpoints

Keep the source family for paired mode initially. All browser endpoints are
same-origin and behind deployment admission where applicable.

| Method and path | Request / result | Authority |
|---|---|---|
| `GET /api/v1/tenants/{fixedSlug}/public` | Safe room/runtime metadata; primes browser cookie | Admitted visitor; only fixed slug |
| `GET /api/v1/tenants/{fixedSlug}/instances` | Exactly one room's availability | No identities; do not expose persona catalog |
| `POST /api/v1/sessions` | SessionCreateRequest + `Idempotency-Key` header; session cookie and response | Valid browser cookie; atomic unoccupied seat |
| `GET /api/v1/session` | Current session and ownership state | Participant cookie plus requested tab context |
| `POST /api/v1/session/recover` | Reissue owned participant cookie | Signed browser cookie; same owned seat only |
| `PUT /api/v1/session/controller` | ControllerRequest → ControllerResponse | Owned session; takeover explicit |
| `DELETE /api/v1/session` | Release idle seat and participant cookie | Owned session; cannot silently abandon active call |
| `POST /api/v1/session/reset` | `{ idempotencyKey }`; cleanup own session/call | Signed browser identity; never global room reset |
| `PUT /api/v1/agent/presence` | `{ state, idempotencyKey }` | Agent controller; only valid source transitions |
| `POST /api/v1/agent/heartbeat` | Renew presence | Agent controller |
| `POST /api/v1/calls` | StartCallRequest → offer | Caller controller; available Agent; capacity |
| `POST /api/v1/calls/{id}/accept` or `/decline` | `{ idempotencyKey }` → CallResponse | Offered Agent controller |
| `GET /api/v1/calls/{id}` | CallResponse, safe connection state | Assigned participant controller |
| `POST /api/v1/calls/{id}/end` | `{ idempotencyKey, lastSequence }` → terminal response | Assigned controller; idempotent provider/media cleanup |

Preserve `X-Pilot-Controller-ID` and `X-Pilot-Controller-Epoch` during the
initial extraction; cosmetic header renaming is not required. Shared Kit/media
adapters supply equivalent authority as specified in the BFF spec. Do not put
cookies or bearer credentials into URLs.

### Errors and recovery

Use the source error envelope:
`{ error: { code: string, correlationId: string, message: string } }`.
Preserve specific source error codes in the extracted schemas/tests rather than
flattening failures into “something went wrong.”

| Condition | HTTP behavior | UI behavior |
|---|---|---|
| Cookies unavailable | 400 `COOKIES_REQUIRED` | Explain first-party cookie requirement; no retry loop |
| Missing/expired authority | 401 or source session-expiry response | Stop capture/stream, offer restore or rejoin |
| Cross-origin or wrong role | 403 / ownership-safe denial | No optimistic role change |
| Occupied seat, stale epoch, busy call, conflicting idempotency | 409, specific code | Refresh state; explicit takeover only for owned session |
| Unknown or unowned call | Ownership-safe 404/denial | Do not reveal call contents |
| Invalid fields / excessive body | 422 / 413 | Bounded validation message |
| Admission/rate/capacity limit | 429 or source capacity response | Show retry state; do not create another call |
| Persistence/provider unavailable | 503/502 | Preserve uncertain action identity; reconcile before retry |

## Invariants

1. Joining a room does not create a provider conversation or open a microphone.
2. Server ownership is authoritative. Browser role, route, local storage, and
   BroadcastChannel messages cannot grant authority.
3. One browser identity owns at most one paired role. Duplicate tabs cannot
   both control that role. Takeover fences REST, media, and live SSE.
4. Lost session cookies may be recovered only from the same signed browser
   identity. Browser reset can end that browser's call, but cannot revoke the
   peer's separate session or clear an unrelated call.
5. Agent acceptance starts provider setup. A voice call is active only when
   provider setup and both audio legs are ready. Declined/expired offers do
   not quietly leave an Agent available for another unsolicited call.
6. Microphone starts only after a user gesture. End, takeover, lease loss,
   navigation, and failure close capture/playback and the relevant sockets.
7. Caller responses never include Agent-only assistance; hiding cards is not
   sufficient. Replay, live SSE, and mutation checks enforce the same audience.
8. Hosted cookies are HttpOnly, Secure, SameSite=Lax, Path=/, no Domain, with
   the source's signing/domain separation and server-side digest checks.
   Preserve the `__Host-` protection. Any loopback-development relaxation is
   isolated from hosted config and tested; never disable Secure in production.
9. One same-origin deployment serves UI, BFF, SSE and media; no browser ADC,
   provider credentials, or Optum identifiers/configuration.
10. A single-room launch is a deliberate capacity limit, not support for an
    arbitrary number of independent customer pairs.

## State profiles and deployment constraints

The shipped leave-behind profile uses one app process and one shared
process-local repository for the room, sessions, call lifecycle, receipts,
event replay, feedback, and rate fences. A process or revision replacement
resets the room. The UI must return both testers to the lobby without claiming
that the interrupted conversation recovered. Raw microphone audio is never
written to either storage profile.

`storage.mode` is the only persistence switch:

- `memory` is the checked-in default. It requires no Firestore project, ADC,
  IAM, database, migration, or retention job. It is the normal leave-behind
  profile for one Caller and one Agent who can rejoin after a restart.
- `firestore` is an explicit durable profile for restart recovery, retained
  history, or a future topology that needs state outside one process. It
  requires an explicit project and database configuration, dedicated IAM, a
  retention decision, and the Firestore emulator/restart gate before release.

- Customer access policy is a release gate. A plain discoverable URL is not
  sufficient authority to create billable conversations. Choose protected
  identity or a time-limited/revocable invite before deployment; no new user
  directory is required by this spec.
- The source's audio registry and broadcaster are process-local. Initial hosted
  operation therefore requires exactly one worker, one media-owning process,
  one serving revision, and no revision traffic split. Min/max instance settings
  and session affinity reduce process movement; they do not guarantee process
  survival or make memory durable. Drain calls before deployment and prove a
  clean lobby reset after replacement. The Firestore profile additionally
  proves active-call recovery and cleanup across restart.
- Size concurrency and limits for both browser media sockets, event streams,
  ordinary HTTP traffic, two steady provider streams, and up to four provider
  streams during overlapping rotations. Bound call duration, reconnects,
  admission attempts, and per-operation costs.
- The memory profile retains transcript, feedback, and events only for the
  process lifetime. The Firestore profile must select and document retention
  and deletion before deployment. Do not store raw microphone recordings.
  Customer-facing instructions require synthetic data for this demo.

## Migration and verification

Implement with the BFF spec in vertical slices, not an isolated lobby followed
by an unrelated backend rewrite:

1. Fix and prove the actual Kit transport against real local BFF routes, keeping
   standalone and catalog working.
2. Extract one-room session/call authority and shared transactional state with a fake
   provider. Exercise claim → offer → accept → events → end → next call.
3. Connect two browser audio legs and the existing Agent cockpit; test restore,
   takeover, stale actions, disconnect, and browser-owned reset.
4. Rehearse an authorized synthetic call on neutral live resources over HTTPS,
   then apply customer admission/retention/budget and deployment acceptance.

| Claim | Required proof |
|---|---|
| Lobby is single-room and understandable | Catalog fixtures + browser click-through of both roles; no instance/persona picker |
| Seat/controller isolation | Port source tenancy/routing and session tests; add simultaneous claims, copied-tab storage, stale epoch and same-profile second-role denial |
| No stale data reader | Existing SSE remains open during takeover/expiry/reset; prove no newly committed data reaches revoked reader |
| Standalone remains usable | Existing catalog/demo tests; one presenter completes text and single-mic role switching without a second browser |
| Caller privacy | Negative REST/replay/SSE/mutation tests with Agent-only events; network assertions, not just hidden UI |
| Voice is genuinely paired | Two independent browser contexts with synthetic audio; then two real browser profiles/devices and microphones on HTTPS |
| Reusable after failure | Refresh either role, permission denial, tab crash, failed setup/end, reconnect, repeat call; no stranded seat or live track |
| Default restart is safe | Replace the memory process during a staged call; both browsers return to a clean lobby, stale credentials/callbacks cannot mutate a new call, and no provider/audio ownership remains |
| Optional durable recovery works | With `storage.mode = "firestore"`, pass the Firestore emulator transaction/restart/repeat-call gate before any deployed recovery claim |
| Ready to leave behind | Access denied outside admission, call/time/rate limits, neutral-resource readback and a one-worker/one-revision reset runbook; add retention/IAM evidence only when Firestore is selected; record exact candidate |

Before candidate review run the existing repository gates:

```bash
make check
make ci
```

The implementation must add the new tests to these gates and check in a
two-browser rehearsal procedure. None of the browser/cloud acceptance rows is
claimed complete by this specification. Deployment choices above need approval
before live resource use; isolated implementation can proceed once the work
contract is approved.
