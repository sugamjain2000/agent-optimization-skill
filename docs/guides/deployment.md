# Cloud Run deployment

## Default template service

The deployment target is `agent-assist-demo-console-1` in `losoya-demo-1`,
`us-central1`, at <https://aa-demo-console.losoyab.demo.altostrat.com>.
The accepted revision is `agent-assist-demo-console-1-00003-nem`, built from
`e18f10fdb2edb64592bed9092414e45f6f6256fd`.

One image serves `demo-build/demo-example/03-build` through FastAPI: `/` opens
the demo director, `/replay.html` opens the Cymbal Health benefits consultation
Replay with Google UI Modules by default, and `/index.html` is the live presenter
entrypoint. No live provider is configured. The blank `demo-build/03-build`
template remains unchanged. `server.static_root` selects the built frontend;
`server.static_entrypoint` chooses the page at `/`.

Cloud Build builds the image and exercises its real HTTP/static and Replay
boundaries before publishing it. Source uploads exclude local environments,
credentials, caches and dependency directories. IAP protects the service for
`admin@losoyab.altostrat.com`, `Robert.Losoya@gmail.com` and
`losoyab@google.com`, plus the existing inherited `google.com` domain grant.
The shared HTTPS load balancer routes this hostname through
a dedicated backend and serverless NEG. The runtime uses
`loso-demo-app-runtime@losoya-demo-1.iam.gserviceaccount.com`.
Ingress is `internal-and-cloud-load-balancing`; direct `run.app` access returns
404. The deployment runs one worker and one instance, with 100% of traffic on
one revision.

Verification passed: `make ci`, the
[Cloud Build container smoke](https://console.cloud.google.com/cloud-build/builds;region=us-central1/65fbb0c9-3cb2-4923-8869-4a9bc63e4c80?project=losoya-demo-1),
and all 13 hosted Cymbal Replay steps, including native Google guidance, reactive
answers, completed tools and the final summary. Back and Restart worked, with
no browser errors. Gmail sign-in was verified on the initial deployment;
anonymous requests redirect to Google sign-in. A signed-in denied-user check
was not run. Access settings and existing load-balancer routes were preserved,
and startup/error-log checks passed.

After the initial provisioning, update from a clean, verified commit:

```sh
make ci LANES=all
CONSOLE_BUILD_DIR=demo-build/demo-example/03-build make deploy
```

`make deploy` uses Cloud Build, deploys an unserved candidate, waits for Cloud
Run readiness, then moves all traffic to that revision. It preserves IAM, IAP,
DNS and ingress. Set `CONSOLE_BUILD_DIR=demo-build/03-build` to select the blank
starter; the selected build is embedded in frontend and backend.
A deployment-owned `CONSOLE_CONFIG` can
replace the image's neutral runtime configuration when enabling live features.

### Local credentials

Two local credential paths expire independently:

- `gcloud auth login` authorizes the gcloud CLI itself — `gcloud builds
  submit`, `gcloud run deploy`, and service readbacks use it.
- `gcloud auth application-default login` writes user credentials to the
  application-default-credentials store, which local tooling and client
  libraries use.

Either can lapse while the other still works, so when one fails, check the
other before declaring a deployment blocked — a release has shipped through
application default credentials while the gcloud user credential was
expired. Refresh each with its own browser flow (`--no-browser` on a
headless machine). The deployed service authenticates through its runtime
service account (`loso-demo-app-runtime@losoya-demo-1.iam.gserviceaccount.com`),
which follows the runtime identity of the revision — never upload local
credential files or mint service-account keys to deploy.

To return to the accepted revision after a later update:

```sh
gcloud run services update-traffic agent-assist-demo-console-1 \
  --project=losoya-demo-1 --region=us-central1 \
  --to-revisions=agent-assist-demo-console-1-00003-nem=100
```

### Serving settings record

The service shall run with **CPU allocated outside request processing** —
background tasks (deadlines, media cleanup, the controller loop) starve when
CPU is request-only — plus a recorded container concurrency and the one-worker
single-instance bounds this profile requires. Deployment flags in Git describe
intent, not the serving revision; neither CPU allocation nor concurrency is
pinned in this repository.

Recorded 2026-09-16 against serving revision
`agent-assist-demo-console-1-00003-nem` (the revision `status.latestReadyRevisionName`
reports): `run.googleapis.com/cpu-throttling=false` — CPU is allocated outside
request processing, the required posture — container concurrency `80`, CPU
limit `1`, and autoscaling pinned `minScale=1` / `maxScale=1`, the single
instance this profile requires.

## Live leave-behind profile

The deployable leave-behind example defaults to process-local memory. It
expects one room, one Caller browser, one Agent browser, and one running
application process. A container replacement resets the room.

Live provider configuration and presenter admission require their own rehearsal.
The hosted template does not establish live Companion or microphone acceptance.

## Default memory profile

For live paired operation, the checked-in `console.config.toml` deliberately
leaves the runtime disabled. Copy the complete
[`configs/leave-behind.example.toml`](../../configs/leave-behind.example.toml)
outside Git, replace its placeholder HTTPS origin and optional provider values,
mount it, and set `CONSOLE_CONFIG` to that file. Inject a 32-byte-or-longer
`CONSOLE_SESSION_SIGNING_KEY` through the deployment secret boundary, and
protect admission at the service edge.

Keep these runtime controls together:

- one Uvicorn worker;
- one application instance through manual scaling, or minimum `1` and maximum
  `1`;
- session affinity enabled;
- one revision receiving 100% of traffic;
- no traffic split; and
- no revision change during an active demo call.

Minimum instances and affinity reduce interruption risk, but Cloud Run can
still replace the container. The application reports
`persistence.profile=ephemeral_process` and
`persistence.restart_behavior=resets_room` from `/api/readyz` so operators and
automated checks do not mistake this profile for durable recovery.

The runtime service account needs access to the configured Agent Assist and
Dialogflow resources when live features are enabled. Memory storage does not
need Firestore IAM, a Firestore database, or a Firestore project setting.

## Optional Firestore profile

Firestore is for deployments that promise restart recovery, retain history,
or serve pilot-grade testing. It does not by itself make process-local live
fan-out multi-instance safe. To select it, the deployment owner must:

1. Copy `configs/leave-behind.example.toml` to a deployment-owned file outside
   Git.
2. Replace its `[storage]` section with the shape in
   [`configs/firestore.example.toml`](../../configs/firestore.example.toml),
   including an explicit project ID.
3. Set `CONSOLE_CONFIG` to the mounted alternate file.
4. Provision the database and grant the runtime service account the required
   Firestore IAM separately.
5. Verify `/api/readyz` reports `durable_firestore` and `recovers_state`.

Firestore remains lazy and opt-in. The application never infers its Firestore
project from ambient credentials. Firestore persistence also does not replace
the process-local SSE broadcaster; multi-instance real-time delivery requires
an approved fan-out implementation.

## Customer tenant mode (`AA_DEMO_TENANT`)

When deploying into a dedicated customer GCP project or running a customer
leave-behind where external stakeholders do not have `@google.com` or Google
Workspace accounts, enable Customer Tenant mode with environment variables:

- `AA_DEMO_TENANT=<tenant-slug>` (enables fail-closed tenant isolation and
  3-tier RBAC: `caller` < `agent` < `admin`)
- `TENANT_ADMINS=admin@customer.com,fde@example.com` (comma-separated bootstrap
  admin emails)
- `TENANT_BOOTSTRAP_CODE=<one-time-secret>` (allows initial admins to sign in
  at `POST /api/v1/tenant/bootstrap` without Google OAuth)
- `CONSOLE_SESSION_SIGNING_KEY=<32+ byte secret>` (signs `__Host-companion_identity`
  cookies and 7-day HMAC-SHA256 `/invite/<token>` links)

At startup, `validate_tenant_isolation()` refuses to boot if any shared internal
Google project or bucket is referenced. Authenticated `admin` users manage the
tenant roster in `Backplane` (`People & Invites` tab) and generate revocable
7-day `/invite/<token>` links for `admin`, `agent`, or `caller` seats. Agents in
the waiting room (`RoomPreview`) can also click **Invite a Caller** to mint a
caller-scoped `/invite/<token>` link that redirects the recipient directly to
`/join.html?seat=caller` (locked to the Caller seat and `CallerCharacterPicker`
brief, with no access to the Agent seat or `Backplane`). Every session and
archived `CompletedCallBundle` (`calls/{call_id}`) records `agent_email` and
`caller_email` from the verified server-side identity cookie or Cloud IAP JWT.

### Customer leave-behind spin-offs (zero source duplication vs. code-fork escape hatch)

1. **Default path — Spin off a Cloud Run service from this repository (zero workspace duplication)**:
   - **Provision resources**: Author and push the customer's `CompanionAgent` and `ConversationProfile` in `companion-sdk` (`companion push`).
   - **Deploy service**: Deploy a dedicated Cloud Run service (`SERVICE=aa-pilot-<tenant>`, `AA_DEMO_TENANT=<tenant>`, and an isolated Firestore `namespace = "aa-pilot-<tenant>"`) from the existing `agent-assist-demo-console` container image without cloning or copying the repository.
   - **Configure in Backplane**: Sign in as Admin at `/join.html?view=backplane`, select the **`customer_tenant_pilot`** preset (`5. Customer Tenant Leave-Behind`), paste the `companionAgent` or `conversationProfile` resource name to auto-resolve the binding, run **Verify + Live Lookups** in the **Journey Readiness Matrix**, and generate 7-day `/invite/<token>` links in **People & Invites**.
2. **Escape hatch — When bespoke code changes are required**:
   - Only create an isolated worktree (`git worktree add`) or standalone customer repository (`new_aa_demo.sh`) when the engagement requires bespoke React UI components or custom backend Python routes that do not belong in the shared console.

## Related work

Use [05-deploy](../../demo-build/05-deploy) for the demo-specific release notes
and launch instructions. [Companion sync](../../demo-build/03-build/live-companion/README.md)
configures a live Companion during building and testing.

Sources: [runtime configuration](../../middleware/gateway/src/companion_gateway/config.py),
[state and persistence](../reference/state-and-persistence.md), and the linked configuration
examples. These settings describe the live paired runtime; standalone Replay
usage and packaging are documented in [Companion Replay](companion-replay.md).
