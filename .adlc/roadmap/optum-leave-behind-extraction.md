# Optum extraction assessment

## Post-validation BFF refresh

The user confirms that the Optum BFF completed live validation. The active
extraction source is Optum
`5e757dc416739d0bbb78cfabf8df116aae99ccdf` (`origin/main` at the refresh),
which is 38 commits beyond the original `1ea796a` audit pin. A focused local
run passes 110 provider/routing/event/media backend tests and all 36 Kit tests.
Later local QA commits do not change `backend/`, `frontend/`, or
`middleware/client/` relative to this source pin.

The provider push path now accepts Google-owned Pub/Sub wrapper metadata while
preserving strict inner decoding and push authentication. Conversation context
references and workflow support also advanced, but those changes carry customer
dependencies and a deployment-specific kill switch. They do not belong in the
first core port.

The original findings remain material at the new pin:

- **F1 — stale on the console side; retained for the source pin:** Optum and
  the target shared the same Kit source tree at assessment time, but the
  console's Kit has since been fixed. A relative base resolves against an
  explicit or browser origin (`middleware/client/src/core/client.ts`
  `_resolveUrl`) instead of throwing before EventSource construction, and
  hosts supply the controller ID/epoch the BFF requires through the client's
  `requestContext`, sent on the stream and mutations. Whether the Optum source
  carries the same gap at the current pin was not re-verified for this note.
- **F2 remains:** replay revalidates controller authority, but the open live SSE
  loop caches role and does not revalidate on events or heartbeats.
- **F3 remains:** workflow/tool ingress is correlation-based and deliberately
  unauthenticated. It cannot transfer to a customer leave-behind.
- **F4 narrows:** provider push compatibility is fixed. The Agent host still
  displays an offline footer, gate confirmation remains a typed 501, and the
  validated push output does not include tool result previews or knowledge
  document IDs.

Use [the approved big-rock graph](../spec/optum-companion-bff-extraction.md#big-rocks-and-task-graph)
and [integration run](../work/full-agent-assist-port/RUN.md) for current work.
The older evidence below explains how these findings were derived; its paused
authority statement is historical.

## Frontend-only follow-up

The user paused backend extraction during Optum smoke testing and authorized
the waiting-room frontend preview. This does not refresh or close the BFF
findings below; a post-testing backend audit is still required.

The frontend comparison began at Optum `696f0fb` and was rechecked during
testing at `287dec6`; Optum continues moving independently. Target baseline
remains `c3e7d1e` plus this local frontend work. Untracked scenario-runner
results in Optum were not read or changed.

| Frontend area | Comparison / action |
|---|---|
| `cockpit/` implementation | Matches; Optum additionally has `WorkflowCard.test.tsx`. Keep current cards/grid. |
| `state/` implementation | Matches; Optum adds a tool-history regression test against its own fixture. Keep current reducers. |
| `baseline/`, `middleware/client/src/` | Match. No package/core changes. |
| `styles/tokens.css`, vendored GECX theme | Matched before this increment. The preview adds two Tailwind type aliases to existing title tokens; no generated theme changes. The separate sibling design-system drift remains a distinct gate issue. |
| `styles/app.css` | Optum additionally imports `tw-animate-css` and supplies a reduced-motion override. Recorded, not synchronized by the waiting-room increment. |
| Locked React, React DOM, assistant-ui, Radix, Tailwind, Vite | Matching versions in the inspected lockfiles. Lucide differs: console 1.31.0, Optum 1.34.0. No dependency upgrade in this slice. |
| Host shells, APIs, lobby/session/media wiring | Intentionally different. Shared source parity is not proof that entire frontends or live behavior match. |

The new `frontend/src/hosts/paired/` borrows the source's role-first,
character-in-caller-workspace interaction. It uses current console primitives
and neutral fixture data, not copied Optum personas or session logic. No
shared cockpit, Kit, backend, or generated API contract file was changed.
`RoomPreview.test.tsx` guards the interaction and no-fetch boundary;
`/join.html` and `/catalog.html` own the visual review. Full hosted pairing,
cookies, tab authority, audio and BFF integration remain deferred.

## Original BFF assessment

Assessment date: 2026-08-28. This is a read-only source assessment with local,
isolated tests, not deployment certification. It supports the
[single-room specification](../spec/single-room-customer-leave-behind.md) and
[BFF specification](../spec/optum-companion-bff-extraction.md). Neither is
implemented by this assessment.

## Recommendation

Keep this repository, its React cockpit, feature catalog, and standalone
presenter experience. Add a two-person hosted experience around the same
cockpit and backend. Extract Optum's session/call ownership, durable provider
runtime, media transport, and event delivery as coherent slices. Do not copy
the whole customer application or create another runtime for the hosted mode.

“One room” simplifies the lobby and capacity configuration. It does not remove
the need for seat ownership, tab fencing, provider cleanup, or durable receipts.

## Authority and evidence boundary

- Allowed this turn: inspect source, run isolated local checks, write these
  specifications and documentation in the demo console.
- Not performed: source fixes, application changes, vendor refresh, commits,
  pushes, cloud inspection/mutation, provider calls, or deployment.
- Source of record: [Optum source at
  `1ea796a`](https://github.com/cloud-gtm/optum-financial-aa-pilot/tree/1ea796a9abb468664c4c10c33510debc2ff21660).
- Target baseline: [demo console at
  `c3e7d1e`](https://github.com/loso-code/agent-assist-demo-console/tree/c3e7d1e8586ac8344d7b0e03cca54ae088175efa).
- Both working trees were clean at inspection. Findings refer to these
  revisions, not to a later Optum release or the running customer deployment.
- At closing verification, Optum HEAD was still the same but a concurrent
  change appeared in `deployment/cloud-run-service.yaml`. This audit did not
  write or inspect that deployment delta. Preserve it; it is not part of this
  assessment or the tested source changes.
- The inert vendor snapshot remains `00ecc16670e232ec8131a061e3b25f344f58e76a`.
  It is older than this audit source. Do not mistake it for the runtime to port.

Skills used: system-assessment, to-spec, api-and-interface-design,
security-and-hardening, docs-writer. Repository instructions, the LWS Build
Contract, source implementations, and focused tests informed the assessment.
No external API version claims are inferred from old reference repos.

## As built: where each responsibility lives

Paths in the source column are relative to the pinned Optum repository;
target paths are relative to this repository.

| Responsibility | Optum source | Current target | Decision |
|---|---|---|---|
| Cockpit, cards, proactive/reactive split | `frontend/src/cockpit/`, `state/`, `baseline/`; pilot wrapper `agent/AgentCockpit.tsx` | Same portable cockpit; standalone/catalog/demo hosts | Keep target UI. Directory comparison found only an additional workflow test in Optum's cockpit, not a new card implementation. |
| Headless Kit | `middleware/client/src/` | `middleware/client/src/` | Source trees compare equal. Preserve the contract; repair the host transport boundary, not a second Kit. |
| Lobby and seat ownership | `frontend/src/lobby/useInstanceEntry.ts`, `backend/tenancy/` | None | Adapt to one fixed room with Caller and Agent seats. |
| Browser/tab recovery | `frontend/src/session/`, `backend/tenancy/{cookies,service,store}.py` | No equivalent authority boundary | Adopt signed cookies, recovery, controller lease/epoch, explicit takeover, idle release, browser-owned reset. |
| Offers and lifecycle | `backend/routing/{routes,service,store,models}.py` | `middleware/relay/src/aa_companion_relay/runtime/controller.py`, single in-memory call | Extract source lifecycle, capacity, idempotency, reconciliation. Keep single-operator controls as a host adapter. |
| Provider connectivity | `backend/routing/provider.py`, `core/dialogflow_auth.py`, `agent_assist/` | `middleware/relay/src/aa_companion_relay/provider/`, synchronous text/summary path | Replace the incomplete runtime with source behavior, including asynchronous provider results. |
| Event delivery | `backend/conversation_events/`, provider push ingress | Kit SSE over target memory log; no provider push receiver | Adopt durable event sequence, role filtering, replay/live handoff, receipts and correlation. |
| Audio | `backend/media/`, `frontend/src/media/` | Voice configuration/type surface, no equivalent implemented media stack | Adopt paired browser PCM and two participant BiDi streams. Retain single-mic standalone behavior through a separate authority/input adapter. |
| Suggestion feedback | Kit routes persist feedback and emit `host.feedback` | Target Kit feedback route discards the body and returns 204 | Port actual persistence/echo, not pilot UAT forms or quality dashboards. |
| Workflow events | `backend/companion_tools/{routes,service,sops}.py`, `routing/store.py` | Fixture-driven workflow cards | Port generic tool-to-workflow event mechanics with neutral content and authenticated ingress. |
| Customer testing machinery | Member data, SOP content, judge, ops, session-feedback, engagement/deployment config | Not part of target product | Exclude; keep customer implementation in Optum. |

The source stores are substantial (approximately 1,400 tenancy and 4,100 routing
lines). Their transactions bind ownership, capacity, events, and cleanup.
Deleting every mention of “instance” while copying individual routes would
discard behavior the routes depend on. Initially keep a fixed internal
tenant/instance mapping and proven transactional boundaries; simplify the
customer-facing experience, not the correctness model.

## What the hardening actually buys us

| Mechanism | Failure it prevents | Evidence |
|---|---|---|
| Signed browser and participant cookies; stored token digests | Browser role spoofing, losing ownership on refresh | `tenancy/cookies.py`, `service.py`, tenancy tests |
| Atomic two-seat claim and idempotency | Two callers occupying the same seat; repeated clicks creating new sessions | `tenancy/store.py`, tenancy/routing tests |
| Controller ID + server epoch/lease | A duplicated or stale tab controlling the call or microphone | `session/controller.ts`, `controllerCoordination.ts`, session guard, media tests |
| Browser-owned recovery/reset | Stranded sessions and clearing a stranger's browser session | Session routes/service, reset tests |
| Call/instance/media generations | Late packets or actions leaking into a later call | Routing/media registry and tests |
| Provider setup reconciliation and completion intents | Duplicate provider conversations after timeout; abandoned provider streams | Routing provider/store/service and runtime tests |
| Durable event log + bounded replay/live queues | Missed guidance at connect; unbounded memory for a slow client | Companion stream/store and tests |
| Cookie + exact WebSocket Origin + role binding | Cross-site microphone connection or wrong participant stream | Media routes and WebSocket tests |

Two tabs in one browser profile share cookies and are intentionally not two
participants. Use separate profiles, separate browsers, or separate devices.
Web Locks and BroadcastChannel improve tab coordination; server authority must
still work when those APIs are unavailable.

## Findings to carry into implementation

Evidence labels: **verified** means a local check observed the claim;
**grounded** means inspected source supports it; **unknown** means runtime or
deployment evidence was not obtained. Priority is for this extraction, not a
claim about an exposed Optum deployment.

### F1 — Kit's real browser transport is not connected end to end

Priority: release blocker. Confidence: high. Evidence: grounded, with the URL
failure verified independently using fnm-managed Node.

- Both hosts pass relative bases (`/api/v1/kit` in Optum and `/api/demo/kit`
  here). `middleware/client/src/core/client.ts`, `connect()`, calls
  `new URL(baseUrl + '/stream')` without a base. That throws `TypeError: Invalid
  URL` before an EventSource is constructed.
- Optum `frontend/src/agent/agentKitClient.ts` supplies cookies but explicitly
  has no controller identity seam. `backend/conversation_events/kit_routes.py`
  requires controller ID and epoch on the stream and mutations. The Kit sends
  neither. Resolving the URL alone will not fix authorization.
- The passing server tests supply controller headers themselves; cockpit tests
  can substitute a mock transport. Neither establishes real host-to-server
  compatibility.

Required proof: actual Kit client, host authority adapter, actual FastAPI
routes, synthetic provider. Test connect, ask, summary, feedback, reconnect,
controller takeover, and absent/stale credentials without a transport mock.
Do not fix this by relaxing server authorization.

### F2 — Existing SSE readers are not continuously fenced

Priority: release blocker for paired customer use. Confidence: high for the
code path; runtime exploitability not exercised.

`kit_routes.py:stream_companion_events` authorizes the initial request and
replay pages, then caches the role and reads the live broadcaster. That live
loop does not revalidate session/controller authority before delivering each
record or heartbeat. A connected old tab can therefore outlive the authority
check that admitted it. Media has stronger ongoing fencing.

Require revocation/takeover/expiry checks on live delivery and bounded idle
revalidation. A former controller must stop receiving new conversation data;
its socket closing in the UI is not an authorization control.

### F3 — Tool-ingress trust does not transfer to a leave-behind URL

Priority: release blocker if tools/workflows are enabled. Confidence: high
for source behavior; deployed reachability unknown.

`backend/companion_tools/routes.py` intentionally has no OIDC gate and cites
synthetic data plus internal ingress/load balancing. Its dependency accepts
`X-CES-Session-Id` or a query `session_id` to locate an active call. Correlation
is not caller authentication. A hosted demo cannot inherit that assumption
merely by copying the route.

Keep generic workflow functionality, but require an approved trusted service
ingress or authenticated gateway and call-scoped authorization. If the tool
sandbox cannot send credentials, its approved gateway must supply trust; do
not substitute an unguessable session ID for authentication. Customer business
tools and records are excluded regardless of their synthetic status.

### F4 — Current “live” labels and documentation overstate or lag the code

Priority: acceptance requirement. Confidence: high, grounded.

- The target has live text code; README/RUN text still describes a scaffold or
  an unimplemented text slice. That is not evidence of live acceptance.
- The target controller lacks asynchronous push ingestion and returns a
  pending-transport timeout for reactive output it cannot receive.
- Source workflow endpoints now emit `workflow_state`; older architecture
  prose saying workflows are never emitted is stale.
- `CockpitGrid` and the pilot wrapper hard-code “no live systems connected.”
  That cannot remain the footer when the source is Dialogflow.
- Gate confirmation is a typed 501 in the source. A card in the catalog does
  not prove that a live capability is implemented.

Require separate labels for fixture, live Dialogflow, and host-composed events;
keep runtime capability availability distinct from renderable Kit types.

## Interface and security review

### Five-plane reconciliation ledger

| Plane / claim | State | Evidence and consequence | Next probe / owner |
|---|---|---|---|
| Intent: standalone remains; paired leave-behind is additional | TRACED | Current user request; older no-lobby rules conflict. Supersession notes now distinguish proposed scope from existing implementation. | Review the two specs before authorizing an execution run. |
| Source: Kit host can call the BFF as configured | SUSPECT | F1: relative URL fails locally; controller context absent. Both trees were initially clean; the later deployment-only delta was not assessed. No browser transport test was run. | BFF spec: actual Kit → real routes integration. |
| Source/runtime: an open stream loses access on takeover | SUSPECT | F2: live SSE loop lacks authority revalidation; deployed behavior unobserved. | BFF spec: keep old stream open and test revocation. |
| Runtime: current deployed customer app uses this exact source/config | UNVERIFIED | No running process/deployment revision was inspected; test processes used isolated local dependencies. | Release owner: read back candidate and configuration before live acceptance. |
| State: lifecycle/receipt/cleanup invariants hold under local repository tests | TRACED | Source tenancy/routing/provider tests pass, including retry/reconciliation cases. This is test-adapter evidence only. | Port tests; add Firestore emulator/concurrency and restart proof. |
| State: hosted retention, database namespace and revision ownership are correct | UNVERIFIED | Durable store code inspected; live data, retention and deployment topology intentionally not read. | Deployment owner: approve neutral persistence/retention and prove drain/restart. |
| External: tool ingress is protected and provider resources are ready | UNVERIFIED | F3: code relies on deployment trust; IAM/ingress/profile bindings not inspected. | Owner selects admission/tool trust and neutral resources; then isolated live proof. |
| Target baseline: repository safety gate passes | SUSPECT | Documentation pass found pre-existing sibling theme drift; target theme equals its committed HEAD. | Existing design-system owner reconciles drift before implementation candidate gate. |

Assets: call ownership, transcript and assistance, feedback, microphone audio,
provider budget, signing keys, provider correlation identifiers. Browser
input, provider/tool payloads, and cross-tab messages are untrusted.

| Boundary | Required rule | Remaining evidence |
|---|---|---|
| Customer → hosted application | Admission before billable actions; signed session still required after admission | Access mechanism and deployed policy not selected |
| Browser → REST/SSE | Same-origin protection, role/call/controller authorization, schema bounds, idempotency, safe errors | F1/F2 integration tests and deployed origin test |
| Browser → media | Cookie + exact Origin + hello authority; bounded PCM and generation fencing | Two real microphones, autoplay/permissions and interruption tests |
| Pub/Sub → BFF | Verified OIDC audience/issuer/service identity; durable receipt before acknowledgement | Isolated push route tests pass; live subscription/IAM uninspected |
| Tools → workflow bridge | Authenticated service, active-call correlation, allowed transition, duplicate handling | F3 design and integration proof |
| BFF → Dialogflow | Server-only ADC/quota/resource configuration; uncertain setup/completion reconciled | Real neutral profile and account access unverified |
| Process → persistence/fanout | Durable records; one media/event owner; no cross-revision call splitting | Hosted storage, retention, drain/restart rehearsal outstanding |

Public exposure, IAM, secret values, storage retention, and the deployed Optum
revision were not inspected. No claim of “secure for public use” follows from
this audit. This is not a complete penetration test or dependency review.

## Verification performed

All commands below ran against the pinned Optum checkout with installed locked
dependencies and isolated test fixtures, not customer/cloud state.

```bash
# Optum backend directory
PYTHONDONTWRITEBYTECODE=1 uv run --locked --no-sync pytest -q -p no:cacheprovider \
  tests/test_companion_stream.py tests/test_kit_client_body.py \
  tests/test_live_companion_runtime.py tests/test_provider_runtime_contract.py \
  tests/test_provider_push_auth.py tests/test_voice_websocket.py \
  tests/test_voice_media.py tests/test_voice_provider_stream.py
# 98 passed; one Starlette/httpx deprecation warning.

PYTHONDONTWRITEBYTECODE=1 uv run --locked --no-sync pytest -q -p no:cacheprovider \
  tests/test_tenancy.py tests/test_routing.py
# 51 passed.

# Optum repository root
fnm exec --using "$(cat .node-version)" npm --prefix frontend run test -- \
  src/session/controller.test.ts src/session/SessionRouteGuard.test.tsx \
  src/session/ResetPilotSessionDialog.test.tsx
# 9 passed across 3 files.
```

Not run: complete `make ci`, Firestore emulator integration, real browser
click-through, real Kit-to-BFF call, live Dialogflow/Pub/Sub, deployed HTTPS
voice, provider stream rotation over a long real call, or a two-customer
isolation test. The two specs name those acceptance gates rather than marking
them complete.

## Superseding persistence decision (2026-08-30)

The implementation completed after this audit supports both repositories. The
leave-behind now ships with process-local memory as its explicit default: one
room, two testers, and a clean-lobby reset after process replacement. Firestore
is retained only as an opt-in durability profile for restart recovery or
retained history. This supersedes the recommendation below but does not change
the historical source findings or their evidence status.

## Decisions still requiring human/deployment approval

At the time of the audit, the technical recommendation was one fixed room,
shared BFF, Firestore-backed hosted state, and a single media-owning process.
The persistence portion is superseded above. No infrastructure change followed
from this audit.

Before deployment choose customer admission (protected identity versus
time-limited invite), neutral cloud resources, allowed budget/call duration,
data retention, and trusted tool ingress. No choice is needed to review these
specifications or implement their isolated tests after approval.

## Documentation-pass validation

The target's `make repo-check` currently fails its sibling design-system
comparison: vendored `gecx-theme.css` differs from the sibling generated
`widget-theme.css`. No theme or other application source was changed in this
audit. Do not re-vendor styling under this documentation task or call the full
repository gate green. Reconcile that pre-existing baseline before the next
implementation's candidate gate.

All 16 changed/new Markdown files passed local-link, code-fence and trailing
whitespace checks. `git diff --check` passed. No Optum files were changed by
this audit; the concurrent deployment delta noted above remains untouched.
The target diff contains documentation only.
