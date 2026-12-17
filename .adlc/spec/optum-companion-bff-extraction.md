# Optum Companion and Dialogflow BFF extraction

## Summary

Replace the demo console's partial live runtime with the working mechanisms in
the Optum pilot: Companion Kit endpoints, Dialogflow conversation/participant
lifecycle, text and two-participant audio, asynchronous provider results,
durable replay, and feedback. Connect them to the console's existing React
cockpit. “Full BFF” means the complete conversation/assistance path, not Optum's
entire customer-testing application.

Status: approved and running on `integration/full-agent-assist-port`. The
[assessment](../roadmap/optum-leave-behind-extraction.md) now pins Optum
`5e757dc416739d0bbb78cfabf8df116aae99ccdf` and integration baseline
`c3e2891`. The user confirms that the Optum BFF passed live validation. A
focused local source run passes 110 backend and 36 Kit tests. This establishes
the provider BFF as the extraction source; it does not close the source's Kit
browser bridge, continuous SSE authorization, or tool-ingress gaps. The
[single-room specification](single-room-customer-leave-behind.md) owns customer
entry and paired authorization.

## Scope

### In

- One shared conversation runtime for standalone and paired hosts.
- Native `companion_event_v1`, Kit SSE, inquiry, summary, feedback, and honest
  unsupported responses for unimplemented operations.
- Provider setup, participants, text analyzeContent, reactive inquiry,
  summary generation, asynchronous push/BiDi results, normalization, and
  provider completion/reconciliation.
- Role-bound browser audio, peer playback, two Dialogflow participant BiDi
  streams, rotation, transcript updates, media cleanup and recovery.
- Durable call state, event ordering, provider receipts/correlation, operation
  identities, retries, and privacy-safe observability.
- Generic tool-driven workflow mechanics only after an authenticated bridge
  and supported live Companion binding are proven with neutral content.
- Existing cockpit, proactive/reactive separation, full feature catalog,
  host input controls, and accurate source/capability labels.
- A customer-neutral, API-only two-seat runner that proves named Companion
  events without a frontend, retains no cookies/provider payloads, and always
  releases the call and sessions. This is a firing smoke, not a quality judge.

### Out

- A second Kit schema or hand-invented provider events; a new package/repo
  extraction project is unnecessary for this work.
- Optum tools for member context, substantiation, duplicate cases, card
  reissue, synthetic member records, knowledge/SOP content, configs or IDs.
- Pilot quality/judge dashboards, ops administration, session survey forms,
  export workflows, customer traces, and engagement material.
- New live support for gate confirmation, translation, or blackboard merely
  because the Kit has corresponding payload types.
- SIP/PSTN, a CCaaS connector, CXAS self-service handoff, multi-instance scale,
  durable audio recording, or importing every historical AA reference repo.
- Modifying Optum, creating cloud resources, or running billable calls now.
- Optum's auto-judge, customer scenario catalog/results, QA/ops surfaces,
  forced operator reset, customer Companion YAML, or unauthenticated tool
  routes. The neutral headless runner above borrows only the API-driving and
  cleanup pattern.

## Architecture and data flow

```text
existing React cockpit / shared Kit reducer
  ├─ standalone host: presenter owns both participant inputs
  └─ paired host: caller/agent authority from spec 1
       │
       ├─ lifecycle REST / text mutations
       ├─ Kit inquiry, summary, feedback + replay/live SSE
       └─ authenticated PCM WebSockets
                │
         one FastAPI BFF
         ├─ authority → call runtime → durable state/event log
         ├─ media registry → peer playback + role-bound BiDi streams
         ├─ provider setup/analyze/query/summary/complete adapter
         ├─ authenticated Pub/Sub ingress + shared normalizer
         └─ authenticated generic workflow bridge
                │
         Dialogflow runtime / configured Companion
```

The host never calls Dialogflow directly. There is one event log and one
provider lifecycle per call. A mode selects authorization and input behavior,
not a parallel provider implementation. The paired browser's role is derived
from its session; only explicit presenter authority may author both roles.

### Extraction ownership

Source paths below refer to Optum `5e757dc`. Proposed target paths live
under the existing `console` package; preserve behavior before restructuring.

| Source | Target ownership | Adopt / adapt / keep |
|---|---|---|
| `routing/provider.py`, `core/dialogflow_auth.py` | `middleware/relay/src/aa_companion_relay/provider/` | Adopt provider port, regional endpoint/quota behavior, deterministic setup, reconciliation and completion. Replace duplicate target implementation after parity. |
| `agent_assist/{event_decoder,live_normalizer,normalization}.py` | `middleware/relay/src/aa_companion_relay/provider/` | Adopt verified source parsing and safe projection; remove customer summary vocabulary/config. Do not keep two normalizers. |
| `routing/{models,service,store}.py` | `middleware/relay/src/aa_companion_relay/runtime/` | Extract call/operation log, receipts, correlation, transaction/retry/cleanup semantics. Spec 1 supplies room authority. |
| `conversation_events/{companion_models,pilot_models,stream,kit_routes,routes}.py` | `middleware/relay/src/aa_companion_relay/events/` and API routers | Preserve Kit wire vocabulary; keep server-only audience metadata separate. Port route request semantics and SSE delivery. |
| `provider_events/{auth,routes}.py` | `middleware/relay/src/aa_companion_relay/provider_events/` | Adopt strict push identity, payload bounds and receipt handling; bind only neutral deployment resources. |
| `media/` | `middleware/relay/src/aa_companion_relay/media/` | Adopt protocol, registry, stream adapter, rotation, teardown, and tests; authority remains host-specific. |
| `frontend/src/media/` | `frontend/src/media/` | Adopt capture/playback worklets, permission preparation, socket lifecycle, resampling and bounded playback. |
| `frontend/src/agent/agentKitClient.ts`, action adapter | Shared host transport in `frontend/src/hosts/shared/` | Adapt, do not copy its missing-controller seam or relative-URL failure. |
| `companion_tools/{service,models,routes}.py` workflow-only paths | `middleware/relay/src/aa_companion_relay/workflows/` | Defer until the core call passes. Extract neutral workflow mechanics only behind authenticated ingress; never copy customer tools, directory, prompts, or correlation-only trust. |
| `resilience/rate_limit.py`, safe logging/security middleware, relevant config | Runtime composition / `console` configuration | Retain limits, safe errors, correlation and same-origin protections; no customer resource values. |
| Target `middleware/client/src/`, `cockpit/`, `baseline/`, `state/`, fixture hosts | Keep | Current Kit source matches Optum. Keep our visual components and theme. Add host seams only. |

The runtime has two repository profiles. Checked-in and default hosted
configuration uses one shared in-memory backend; Firestore remains an explicit
durability profile. Preserve atomicity across record updates in both profiles
rather than splitting a transaction simply to make file sizes smaller. Do not
infer or provision Firestore from ambient credentials: its project/database,
IAM, retention, emulator gate, and deployment choice are explicit.

## Contract

### One browser event schema

Preserve the existing Kit envelope and payload definitions. Use the current
`middleware/client/src/core/types.ts` and source `companion_models.py` as the
contract sources and check their compatibility in tests:

```ts
type Envelope = {
  schemaVersion: "companion_event_v1";
  eventId: string;
  conversationId: string; // opaque application call ID
  sequence: number;       // integer >= 1, per-call order
  occurredAt: string;     // timestamp
  kind: string;          // existing constrained Kit kind vocabulary
  payload: CompanionPayload;
};
```

Core payload types remain `conversation_state`, `participant_media`,
`human_message`, `companion_message`, `proactive_guidance`, `companion_status`,
`smart_reply`, `sentiment`, `summary`, `blackboard_update`, `translation`,
`workflow_state`, `gate_pending`, `tool_execution`, `operator_inquiry`, and
`operation_update`. Preserve existing `host_connection` and `host_feedback`
extensions. Do not rename the schema to match a demo/customer brand.

The stored record additionally has server-only `visible_to` audience metadata.
Never serialize it as a replacement for filtering. Use the same visibility
checks for replay and live delivery; the Caller cannot receive Agent-only
inquiries, guidance, tool history, or feedback. Standalone presenter authority
may view the combined conversation without exposing that power to paired
sessions.

Sequence allocation, provider receipt, and state change commit atomically.
Broadcast only after commit. Duplicate provider delivery must not create a
second semantic update; real changes to an existing tool execution must still
be emitted. Both the Kit reducer and the host transcript fold must handle
repeated replay events without duplicate UI, even though `onEnvelope` is called
before the current Kit reducer deduplicates.

### Kit endpoint family

Canonical paired paths are `/api/v1/kit/*`. Retain `/api/demo/kit/*` as thin
standalone-authorized adapters during migration; both call the same services,
not two event stores. Only remove old paths after all local hosts/tests move
and the deprecation is recorded.

| Method and path | Request | Result / semantics |
|---|---|---|
| `GET /api/v1/kit/stream` | `conversationId`, `afterSequence=0`; controller ID/epoch in query for native EventSource | Authorized, role-filtered replay then live `text/event-stream` |
| `POST /api/v1/kit/inquiry` | `{ conversation, query, inquiryId?, idempotencyKey?, lastSequence?, operationId? }` | 202 operation; replayable inquiry and correlated answer/status |
| `POST /api/v1/kit/summary` | `{ conversation, sections?, idempotencyKey?, lastSequence? }` | Operation response; generator configuration owns sections; source accepts but does not honor requested section selection |
| `POST /api/v1/kit/feedback` | `{ conversation, suggestionId, rating, reasonCode?, editedText?, sequence?, turnIndex? }` | Persisted verdict and safe `host.feedback`; 201 changed / 200 repeated verdict |
| `POST /api/v1/kit/gate` | `{ conversation, toolCallId, action: "CONFIRM" | "REJECT", overrides? }` | Source model maps the external camelCase field to `tool_call_id`; it accepts/ignores extra gate fields, including `overrides`, and returns authenticated typed 501 `GATE_CONFIRMATION_UNSUPPORTED` until a real confirm/reject operation exists |

Preserve source strict models and bounds: conversation 1–128 chars, inquiry
query at most 4,200 before one marker strip/normalization to 4,000, nonblank
question, nonnegative cursors, idempotency key 8–128 chars where supplied.
Feedback rating is `HELPFUL | UNHELPFUL`; inappropriate is
`UNHELPFUL` plus `reasonCode: "INAPPROPRIATE"`, not a third rating. Edited text
is stored only under the configured retention policy, not echoed to the Caller
or included in generic logs. `turnIndex` is not the server event cursor.
The Kit's established public vocabulary also includes `CLICKED_AND_COPIED` and
`DISMISSED`. R3 must either extend the BFF's typed mapping for those two values
or return an explicit unsupported response; Kit must not silently coerce them.

Source compatibility permits keyless Kit requests. Our host must nevertheless
preserve one stable inquiry ID and mutation identity through retries. Summary
needs a stable action idempotency key rather than a new operation after every
ambiguous timeout. Never claim a 202 means the companion answered or that a
local “stop” action cancelled a provider operation.

### Actual Kit transport integration

Implement a host-neutral transport extension in the existing Kit, preserving
mock/no-auth consumers. It must support:

1. An absolute base URL resolved by the browser host from its same origin;
   do not pass a relative base to the current one-argument `new URL()`.
2. Fresh controller ID/epoch for each connection and mutation. Native
   EventSource supplies these non-secret values as query parameters; fetch
   mutations use `X-Pilot-Controller-ID` / `X-Pilot-Controller-Epoch` headers.
   Cookies remain the credential. Never globally monkey-patch fetch/EventSource.
3. Stable per-action mutation IDs and current replay cursors while retaining
   unchanged Kit inquiry/summary/feedback field names.
4. Real connection/open state, surfaced safe errors, bounded reconnect, and
   explicit stop on lease loss, takeover, reset, or component unmount.
5. Reconnect with the last applied cursor and current epoch. Use one reconnect
   owner; do not leave native EventSource retrying alongside manual retries.

Choose a narrow request/stream-context callback seam during implementation and
contract-test it in `companion-kit`; the host knows cookies/controllers, while
Kit core must remain customer-agnostic. Do not drop BFF authority requirements
to accommodate the current client. This closes assessment F1.

### Replay and live stream

- Port `GET /api/v1/calls/{id}/events?afterSequence&limit` for bounded replay and
  diagnostics. The source limit is 200; response includes cursor/completion
  metadata. Hidden events still advance the server's scan cursor.
- Subscribe before replay to close the replay/live race; discard queued
  duplicates at or below the replay cursor. Do not poll the complete log every
  second or create an additional assistance stream per UI panel.
- Retain source bounded subscriber queues (256 records), heartbeat comments
  (15 seconds), and lagging-reader close/replay recovery. Keep no-store and
  proxy buffering disabled.
- Revalidate session, controller and call authority before live data delivery
  and on idle heartbeats; terminate revoked/expired readers. Source checks only
  admission/replay today; this is an intentional hardening addition (F2).
- Preserve role-filtered sequence gaps; gaps are not permission to fetch hidden
  events. A reconnect must recover visible state without inventing events.
- Bound retained UI history independently of the durable log, preserving
  replay/state correctness. Host folds must not append duplicate envelopes
  indefinitely on reconnect.

### Lifecycle and text

Port the source lifecycle and typed request/response schemas described in
spec 1. Add text through `POST /api/v1/calls/{id}/messages` with
`{ messageId, text, idempotencyKey, lastSequence }`. The paired server obtains
the author role from the session, never from body fields.

Keep target `/api/demo/conversations`, `/current`, `/{id}/turns`,
`/{id}/events`, `/{id}/end` and reset entrypoints as compatibility adapters
during migration. The target text vocabulary (`text`) may map once to source
`chat`; it must not create divergent runtime semantics. Explicit presenter
authority permits the existing `authorRole` input for standalone mode only.

Do not import a global unowned one-call controller into the hosted route.
Failed/uncertain sends retain their mutation identity and source reconciliation
behavior. A successful optimistic bubble is not proof that analyzeContent
succeeded. Reset waits for safe backend termination/reconciliation rather than
silently clearing the browser after a failed request.

### Dialogflow provider runtime and asynchronous ingress

Adopt `ProviderSetupPort` behavior, including setup/reconcile, orphan cleanup,
analyze/query, summary, and completion. Preserve:

- Frozen per-call profile/resource/region/quota configuration and two
  participants (`END_USER`, `HUMAN_AGENT`). Joining a lobby alone does not call
  the provider. Standalone Start and paired Accept use the same setup service.
- Deterministic provider conversation identity, stable request identity/send
  time, lost-response reconciliation, participant repair, setup deadlines, and
  cleanup for abandoned/failed setup.
- Provider-to-application correlation indexes, operation records, and durable
  completion intents with bounded retry/reconciliation after process restart.
- HUMAN_AGENT inquiry semantics, replayed `operator_inquiry` identity,
  asynchronous reactive answer association, explicit timeout/failure status,
  and summary generation including allowed post-call results.

Port authenticated JSON Pub/Sub push routes
`POST /api/v1/provider/events/messages` and
`POST /api/v1/provider/events/suggestions`. Accept the source envelope with
`message.data`, `message.messageId`, optional publish time/attributes, and
subscription metadata. Verify token signature, issuer, expected audience and
authorized service identity; a subscription name or message ID is not
authentication. Keep exact decoder support; do not infer support for arbitrary
protobuf wire payloads from a JSON fixture.

BiDi responses and push delivery enter the same correlation/normalization/
receipt pipeline. Persist the receipt and event before acknowledgement; retry
temporary missing-correlation cases rather than acknowledging and losing them.
Handle duplicate and out-of-order results. Apply terminal-call policy so late
guidance cannot resurrect an ended call while permitted summary completion can
still arrive. Record invalid/unsupported outcomes safely and follow the
source's retry-versus-drop policy, with tests for each case.

Browser output is a bounded projection, not raw provider JSON. Preserve
https-only citation sanitation, opaque application IDs, and the source's
suppression of tool result previews. Tool history may show operation identity,
state, timing, and safe labels, not raw member data, arguments or results.
Fixture-only previews can demonstrate UI without weakening the live boundary.

### Voice and media contract

For paired mode adopt `WS /api/v1/calls/{callId}/media`, same-origin signed
session authentication and the existing strict `media_protocol_v1`:

```ts
type MediaHello = {
  type: "hello";
  schemaVersion: "media_protocol_v1";
  controllerId: string; controllerEpoch: number;
  mediaSessionId: string; clientVersion: string;
  lastSequence: number; traceparent?: string;
};
```

Require hello within the source deadline (5 seconds). `mediaSessionId` is
16–128 safe identifier characters; controller ID is 8–128, epoch >= 1,
clientVersion 1–80, cursor >= 0. Derive role and call binding server-side.

Binary frames are prefix `0x01` followed by mono signed 16-bit little-endian PCM
at 16 kHz. Audio payload is 10–100 ms (320–3,200 bytes); total frame/control
limit is 4,096 bytes. Preserve hello/ack, mute and ping controls, server-assigned
media generations, byte/rate limits, bounded queues, and stale-generation
rejection. Do not substitute encoded MediaRecorder blobs for this protocol.

Each role's audio is sent to its matching participant stream and to its peer's
playback, never looped back as the sender's remote audio. One call has two
steady Dialogflow BiDi streams, not one mixed recording. Preserve config-first
streaming, initial silence primer, idle keepalives, 14-minute rotation with
new-stream overlap, final-offset deduplication, and bounded close drain.
These are source implementation values to regression-test, not claims about
an externally documented service limit.

Standalone has the same two provider participants but one microphone; an
authorized presenter selects exactly one participant stream at a time. Use a
separate presenter-authorized media entry adapter rather than adding a
spoofable role field to paired hello. Do not play the presenter's own audio
back as a remote peer. Both paths share PCM/stream lifecycle code.

Port the AudioWorklet capture/playback pipeline and user-gesture preparation.
Prove permission denial, autoplay restrictions, mute queue flushing, browser
suspension, reconnect, stale tab takeover, EOF, provider failure, and End cleanup.
Close all tracks/contexts/worklets/sockets on terminal state. Preserve source
private WebSocket close codes with safe user-facing explanations, including
4400 malformed, 4401 session, 4403 authority/origin, 4409 generation, 4413
size, 4429 rate, and 1011 server/backpressure failures.

### Generic workflow bridge

The current source has workflow support: tools invoke start/advance/complete/
capture, the BFF resolves the active provider call, and the store emits a full
Agent-only `workflow_state` snapshot through the ordinary log/SSE pipeline.
That is host-composed behavior; do not present it as a new native provider
event. The source's older “no workflows emitted” documentation is superseded
by these implementations.

Extract the four operations and transition/capture validation from
`companion_tools`, without importing its member directory or customer SOPs.
Use a small neutral catalog to prove the path. This requires an explicit
contract adaptation: source start/advance/capture now require `member_id` and
invoke member-specific validation. Those fields/validators do not belong in
the neutral runtime. Preserve workflow/step/variable field names and bounds;
replace customer lookup with a neutral catalog validation interface.

Proposed reduced tool requests use snake_case, distinct from camelCase
browser/Kit events. Each includes a bounded `idempotency_key` (8–128 chars),
and these operation fields:

| Tool path under `/api/v1/companion-tools` | Reduced request fields |
|---|---|
| `/start-workflow` | `workflow_ref`, optional `subject_ref`, `seed_variables` (default empty map) |
| `/advance-workflow` | `workflow_ref`, `completed_step_ref`, `captured_variables` (default empty map) |
| `/complete-workflow` | `workflow_ref`, optional `outcome_note` (max 500 chars) |
| `/capture-step` | `workflow_ref`, `step_ref`, `variable_key`, `variable_value` |

`subject_ref` is an optional bounded neutral fixture key (max 80 chars, safe
identifier), bound to the workflow at start; later transitions cannot replace
it. It is not authentication. Retain source bounds: workflow reference at most
80 chars, step reference at most 128, at most 10 variables per command,
identifier keys at most 80 chars, and string values at most 200. Keep the
source's identifier pattern validation. The reduced schema
rejects unknown fields, including `member_id`. Update only the neutral demo's
tool bindings when this contract is implemented; do not rewrite Optum's tools.
Preserve the safe `workflow_tool_result_v1` acknowledgement and existing
`workflow_state` browser envelope rather than introducing new card types.

Provider-invoked operations need authenticated service ingress plus active-call
correlation. Browser capture uses a separate controller-authenticated
`POST /api/v1/calls/{id}/workflows/capture` with `workflowRef`, `stepRef`,
`variableKey`, `variableValue`, `idempotencyKey` and `lastSequence`. It is an
Agent/presenter action and cannot accept a provider session ID as authority.
Validate workflow ID, step ID, permitted transition and captured values, and
retain stable mutation identity so retries cannot advance twice. Workflow UI
updates follow the persisted event, not an optimistic local-only step change.

Tool-sandbox authentication is a deployment gate: select a supported trusted
gateway/identity mechanism before exposing these routes. Do not copy the
source's unauthenticated synthetic-tool assumption (assessment F3). If ingress
is not available, mark live workflows unavailable and retain explicit fixture
coverage; do not mark this workflow slice accepted.

### Capability truth table

“Source-supported” below means implementation inspected, not a live call
verified this turn. Actual profile configuration is a separate prerequisite.

| Surface | Live extraction target | Standalone catalog |
|---|---|---|
| Transcript, call/media state | Provider text/BiDi + host lifecycle | All states |
| Proactive guidance, knowledge citations, suggested replies/questions/actions | Source normalizer, configured Companion and knowledge | All card shapes |
| Reactive companion chat | Inquiry → provider → correlated async answer/status | Success/running/error/timeout |
| Summary | Configured provider generator, including post-call completion | Summary states |
| Smart reply and sentiment | Preserve source normalization; expose only with configured profile support | Full rendering coverage |
| Tool execution/history | Source provider metadata projection and standalone tool-event re-emission | Safe synthetic examples |
| Suggestion feedback | Durable BFF verdict + host echo; not a claim of provider retraining | Rating interaction states |
| Workflow | Authenticated generic tool bridge → host-composed workflow snapshot | All workflow states |
| Gate confirmation | Typed 501 until genuinely wired; disable live action | Labelled simulated pending/confirm/reject |
| Translation / blackboard | No live emission established in this audit; capability unavailable until separately proven | Preserve existing type/rendering fixtures |

Do not let a configuration checkbox manufacture runtime support. Distinguish
configured, unavailable, disconnected, unsupported, and failed. Unsupported
payloads produce the existing typed status instead of silently disappearing.

## Errors, security, and observability

- Use the source `{ error: { code, correlationId, message } }` envelope on the
  new API family. Translate errors explicitly on any retained legacy routes;
  do not change their error shape accidentally during adapter migration.
- Reject missing/stale session/controller authority before an SSE 200. Do not
  retry authorization failures indefinitely. Distinguish 409 conflict/replay,
  413/422 validation, 429 rate, 501 unsupported, 502 provider and 503 dependency
  failures. Eventual provider failures also appear as typed operation status.
- Propagate safe correlation across HTTP, WebSocket setup, provider receipt,
  and operation IDs. Log state, duration and bounded counts, not transcript,
  cookie values, auth headers, query credentials, or tool payloads.
- Apply source origin/Fetch-Metadata, body limits, safe headers, and explicit
  WebSocket Origin checks to the new routes and retained aliases. Do not leave
  `/api/demo` as an unauthenticated bypass after securing `/api/v1`.
- New deployment uses independent configuration, signing secret, state
  namespace, Pub/Sub identity and resource bindings. No Optum identifiers or
  copied customer data, even when synthetic.
- Persistence, single-process media ownership, admission, retention, bounded
  call duration, and rollout/drain rules are owned by spec 1.

## Big rocks and task graph

The integration branch is the only shared line. Workers branch from its current
tip into isolated worktrees, own disjoint files, commit one bounded unit, and
never merge themselves. The coordinator reruns gates and adversarially reviews
correctness, security, architecture, tests, and observability before accepting a
unit. `main` stays frozen until the integrated candidate passes every gate.

| Rock | Outcome | Depends on | Parallel boundary |
|---|---|---|---|
| R0 — Source and contract pin | Pin Optum `5e757dc`, preserve the accepted cockpit/demo baseline, and freeze browser event/API decisions. | None | Coordinator-owned; complete before workers write. |
| R1 — Real Kit bridge | The actual Kit client reaches real FastAPI routes with an absolute same-origin URL, controller identity on EventSource and mutations, stable retry identity, typed errors, replay, and reconnect. Add a real Kit-to-FastAPI contract test; mocks cannot satisfy it. | R0 | Kit/client files only. Backend fixtures may expose the frozen contract but cannot weaken authority. |
| R2 — Shared runtime spine | One call record, event log, visibility policy, idempotency/receipt store, replay/live handoff, ongoing stream fencing, provider completion intent, and profile-aware restart behavior replace the original controller. | R1 contract | Sequential shared seam. One worker owns runtime/event/store files. |
| R3A — Provider and async Agent Assist | Port provider setup, participants, text, summary, reactive correlation, safe normalization, authenticated Pub/Sub wrapper handling, deduplication, feedback, and completion onto R2. | R2 | Provider, provider-ingress, and normalizer files. No session UI. |
| R3B — One-room authority | Port signed Caller/Agent sessions, atomic seats, controller lease/epoch, offer/accept/end, recovery, and privacy onto R2's call identity. Keep one public room and standalone presenter authority. | R2 | Tenancy/session/routing authority and paired host shell. No provider parsing. |
| R4 — Paired text integration | Join R3A and R3B through the existing cockpit. Prove one synthetic-provider Caller/Agent call with transcript, proactive guidance, reactive answer, summary, feedback, takeover, end, and repeat call. | R3A + R3B | Coordinator merge seam; no new renderer or event schema. |
| R5 — Voice media | Port authenticated PCM WebSockets, peer playback, role-bound provider streams, rotation, generation fencing, cleanup, and the retained standalone single-mic adapter. | R4 | Backend and frontend media modules; no cockpit styling. |
| R6 — Companion configuration and release | Adopt neutral versioned Companion YAML, secure workflow ingress, add capability truth labels, run live neutral-profile acceptance, protect admission, document retention/limits/rollback, and deploy one media-owning process. Translation follows its separate spec. | R5 | YAML/workflow and release work may split after the core live call. |

R3A and R3B are the first parallel implementation round. Every other edge is a
real result dependency. If R1 or R2 changes a frozen contract, update this spec
on the integration branch before allocating downstream work.

### Source gaps that must not transfer

- Optum's `HeadlessCompanionClient` still constructs a one-argument `new URL`
  from a relative base, and its Agent host does not pass controller identity.
- The source authorizes SSE admission and replay but does not revalidate the
  active controller in its live-event/heartbeat loop.
- Optum workflow/tool ingress treats a session resource as correlation and has
  no OIDC gate. Correlation is not caller authentication.
- The real Agent host retains an offline footer, gate confirmation is a typed
  501, and current push output omits tool result previews and knowledge document
  IDs. The target must report these capabilities honestly.

### Integration sequence

1. Complete and accept R1, then R2, on bounded worker branches.
2. Cut R3A and R3B from the same accepted R2 integration tip and run them in
   parallel worktrees.
3. Merge through R4 only after both independent gates pass.
4. Port R5 media without changing the accepted cockpit or role authority.
5. Finish R6 configuration and release work. Keep unsupported workflows or
   translation visibly unavailable until their own acceptance passes.

Cost is concentrated in lifecycle/storage extraction and real transport
integration, not card rendering: the Kit trees already match and the cockpit
does not need porting. Workflow code has customer imports to remove; it is not
a copy of four isolated route functions. Do not schedule a whole UI rewrite
or promise a duration before the contract test exposes the actual integration
work.

When a replacement path passes its tests and host acceptance, remove the old
controller/normalizer path and dead aliases in the same reviewed migration.
Keep the old vendor snapshot inert until provenance for retained source and
tests is recorded. Record commit/file provenance in implementing commits and the extraction assessment;
do not silently replace the historical snapshot manifest.

## Invariants

1. One application call owns one provider conversation, two participant
   identities, one durable event log and one cleanup/reconciliation path,
   regardless of host mode.
2. The browser never selects a provider resource or grants itself another
   participant's authority. Retained legacy endpoints enforce the same policy
   as the new family.
3. Event schema, reducer and rendering are shared. Fixture injection cannot
   write into live conversation state or masquerade as provider output.
4. Repository commit precedes broadcast/acknowledgement. Retry identities
   survive uncertain outcomes within the selected profile; no provider call is
   duplicated merely because a browser request timed out. The memory profile
   intentionally does not claim recovery after process replacement.
5. Replay, live streams and mutations enforce the same call/audience authority,
   including after takeover, revocation or expiry.
6. PCM reaches the authenticated role's participant only. Standalone role
   selection is a presenter privilege, not a paired-protocol escape hatch.
7. End/reset/failure reconcile provider and media resources before capacity is
   reused. UI reset does not substitute for backend cleanup.
8. Live event/tool output stays within the privacy-safe projection. Unsupported
   capabilities remain explicit; a fixture demonstration does not enable a
   live action.

## Verification

| Claim | Required proof |
|---|---|
| Real Kit consumes real BFF | Browser/consumer contract test without mocked Kit transport: SSE, ask, summary, feedback, URL resolution, current controller identity |
| Wire compatibility | Python union/JSON fixtures → actual TypeScript Kit reducer and host fold; OpenAPI request/response generation and no schema drift |
| Replay is lossless and private | Event during replay, duplicate events, hidden sequence gaps, bounded queue overflow, disconnect/reconnect, cursor beyond log, denied Caller access |
| Revocation applies to active readers | Takeover/reset/lease expiry while SSE stays connected; old reader receives no new data and cannot mutate |
| Provider side effects are reconciled | Port source setup/lost-response/repair/completion tests; repeat request same result; conflicting body rejected; restart drains unresolved completion |
| Async answers are real | Synthetic push + BiDi deliveries through real ingress/normalizer/log; correlation missing then recovered; duplicate/out-of-order/late events |
| Feedback is not discarded | Durable write/read/echo, changed verdict, retry, inappropriate reason, inaccessible suggestion, no edited text in broadcast/logs |
| Audio is per participant | Port media framing/rotation/rate/generation tests; fake audio two-browser test; real HTTPS microphones and role-labelled transcript |
| Standalone survives migration | Existing catalog/card/UI suites and one-presenter text + mutually exclusive microphone path against the same runtime |
| Workflow is server-driven and secure | Neutral start/advance/capture/complete through real bridge; forged identity denied; duplicate transition safe; reload restores persisted step |
| No customer data escapes | Repository boundary scans plus negative serialization/logging tests with synthetic sentinel secrets and tool result content |
| Default hosted deployment works | Private container/health/static/SSE/WS smoke, neutral live profile, two browser profiles, reconnect/end/repeat-call rehearsal, then process replacement returning to a clean lobby |
| Optional durable deployment recovers | Firestore emulator restart/repeat-call gate, explicit config/IAM/retention, then isolated deployed restart recovery rehearsal |

Port and adapt the source tests named in the assessment; do not delete tests
because customer imports are inconvenient. Replace those fixtures with neutral
ones. Keep Firestore-emulator checks as an explicit opt-in integration target;
ordinary checks and default startup must not require ADC or cloud services.

Existing repository gates from the target repository root are:

```bash
make check
make ci
```

The implementation must wire its new checks into these commands or documented
explicit integration gates. Record candidate SHA, tested config revision,
browser/permission conditions, and redacted outcomes for live acceptance.
The assessment's 149 backend and 9 frontend tests are source regression
evidence only; they do not satisfy the new transport, hosted or live rows.
