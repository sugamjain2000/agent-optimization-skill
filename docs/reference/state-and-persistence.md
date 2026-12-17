# State and persistence

The checked-in `console.config.toml` is a repository-safe local default. It uses
memory storage and leaves the paired runtime disabled, so it does not register
the two-browser session or call routes.

A deployed leave-behind starts from the complete
[`configs/leave-behind.example.toml`](../../configs/leave-behind.example.toml)
copied outside Git. That profile enables one room for one Caller and one Agent
in a single application process. It stores sessions, call state, transcript
events, Companion events, idempotency records, and rate counters in memory. A
container replacement resets the room and sends both testers through admission
again.

Audio is never durable. The media stream and its buffers stay in the process in
both storage profiles.

## Choose a storage profile

`storage.mode` is the only storage switch.

| Mode | Readiness profile | Restart behavior | Use it for |
| --- | --- | --- | --- |
| `memory` | `ephemeral_process` | `resets_room` | The leave-behind deployment default: one process, one room, two testers |
| `firestore` | `durable_firestore` | `recovers_state` | Restart recovery, conversation history, or pilot-grade durability; not multi-instance live fan-out |

Memory mode requires an empty `firestore_project` and the default Firestore
database name. It constructs one `InMemoryDocumentBackend`, then shares that
exact object across paired access, call lifecycle, messages, Companion Kit,
provider correlation, replay, and rate limiting. The storage path does not
construct a Firestore client or discover Firestore credentials.

Firestore mode requires an explicit safe project ID in the selected TOML file.
The application does not infer a project from Application Default Credentials.
It constructs the Firestore client lazily on the first durable operation. Start
with the leave-behind example in a deployment-owned file, replace its storage
section with [`configs/firestore.example.toml`](../../configs/firestore.example.toml),
and set `CONSOLE_CONFIG` to the complete file.

The repository default must remain memory-only. `repo-tooling/checks/check-repository.sh`
rejects a checked-in default that selects Firestore or contains a Firestore
project.

## Run the ephemeral profile on Cloud Run

Copy `configs/leave-behind.example.toml` outside Git. Replace its HTTPS origin
and optional provider placeholders, protect access at the deployment edge,
inject `CONSOLE_SESSION_SIGNING_KEY`, mount the result, and point
`CONSOLE_CONFIG` at it. Do not enable the checked-in repository default in
place; real origins, resource IDs, and secrets remain deployment-owned.

Keep the deployment on one application process and one Uvicorn worker. Route
100% of traffic to one revision without traffic splitting. Use manual scaling
of one instance, or set the minimum and maximum instance counts to one. Enable
session affinity for browser reconnects.

Minimum instances and session affinity reduce cold starts and routing changes.
They do not prevent Cloud Run from replacing the container. A replacement loses
the room because process memory is the state authority. Do not deploy a new
revision during an active demo call.

An authenticated provider callback can arrive after an ephemeral process has
lost its room. When correlation is pending and no nonterminal call exists, the
application acknowledges the stale callback without writing an event. It keeps
retry semantics while a current call is offering, connecting, active, or
reconnecting, which preserves legitimate provider-correlation races.

## Opt in to Firestore

Use Firestore only when the deployment promises state recovery or retained
history. The deployment owner must provide the alternate configuration path,
create the database separately, and grant the runtime service account the
required Firestore access. Selecting Firestore without an explicit project
fails configuration validation before the application starts.

Live SSE fan-out remains process-local. Firestore makes records durable but does
not provide cross-instance live fan-out by itself. A multi-instance deployment
needs a separate fan-out design before it can claim real-time delivery across
instances.
