# Source extraction and security

Scope update, 2026-08-28: the new proposed
[single-room](single-room-customer-leave-behind.md) and
[BFF extraction](optum-companion-bff-extraction.md) specifications supersede
this document's instructions to discard session/routing hardening, feedback,
peer audio and durable state for the new shared runtime. Customer data,
deployment identifiers and unsafe provider payloads remain excluded. The
historical vendor snapshot is unchanged; use the newly pinned source from the
[assessment](../roadmap/optum-leave-behind-extraction.md) for that work.

## Source decision

Use the Optum paired portal as the implementation baseline because its exact
current source is green and contains the latest Agent Assist fidelity work.
Do not begin with the older generic portal and reapply the later changes.

The source snapshot is provenance, not product architecture. Extraction must
move only coherent slices into active root-level application directories.

## Required extraction

Preserve:

- provider conversation setup and privacy-safe exception classification;
- synchronous and callback suggestion normalization;
- canonical typed event models and generated browser schema;
- Agent Assist React state and presentation components;
- text turn, reactive answer, and summary provider calls;
- media framing, two participant streams, transcript normalization, and cleanup;
- same-origin FastAPI/Vite production packaging;
- security headers, restricted CORS, structured safe logging, health, and
  readiness behavior; and
- focused tests that protect each retained contract.

Replace:

- tenant/profile lookup with one typed demo configuration;
- paired-call routing with one single-process demo controller;
- participant role sessions with one opaque presenter session;
- one shared bounded in-memory lifecycle repository by default, while retaining
  Firestore behind an explicit `storage.mode = "firestore"` durability profile;
  and
- multi-page role routes with one console route.

Delete after replacement proof:

- tenancy, lobby, availability, routing, offers, PilotInstance, feedback,
  customer journey simulation, fixture preparation, instance reset, and
  multi-user cross-tab control;
- customer candidate, knowledge, fixtures, capture, UAT, and deployment data;
  and
- any vendor source no longer required for provenance or implementation review.

## Trust boundaries and assets

| Boundary | Threats | Required control |
|---|---|---|
| Browser to FastAPI | spoofing, CSRF, oversized input, duplicate actions | edge authentication, opaque secure session, origin check, typed validation, size/rate limits, idempotency |
| Browser microphone to media WebSocket | unauthorized capture, role confusion, unbounded stream | explicit user gesture, one active role, call/session binding, format and frame limits, bounded reconnect |
| FastAPI to Agent Assist | credential misuse, resource confusion, cost abuse | ambient runtime identity, one allowlisted configured profile, one active call, duration/rate bounds, no browser resource names |
| Provider callback to FastAPI | forged push, replay, wrong-call delivery | verified service identity/audience, opaque correlation, idempotency, terminal-call rejection |
| Provider/Companion output to browser | raw data leakage, unsafe links/markup, prompt/tool misuse | strict allowlist models, safe URL policy, text rendering, typed tool/knowledge projection, truncation |
| Logs and diagnostics | transcript, credential, resource-name, or tool-data disclosure | structured field allowlist, opaque shortened IDs, exception class/status only |
| Source and configuration | customer data, secrets, accidental Optum deployment | inert vendor boundary, no active customer config, secret scanning, placeholder checked-in config, private remote |

## Access and deployment

- Local development binds loopback only.
- Cloud Run is private by default and uses an authenticated deployment edge.
- The application has no user directory or password/login feature.
- Public anonymous invocation that can create Agent Assist conversations is
  prohibited unless a later approved spec adds a bounded operator gate, rate
  limit, budget protection, and shutdown procedure.
- Runtime service accounts receive only the provider, logging, and secret-read
  permissions proven necessary by deployment readback.
- Default deployment uses one worker, one serving revision, no traffic split,
  max instances `1`, an explicit call duration, concurrency compatible with one
  demo call, and a tested clean-lobby reset after process replacement. Session
  affinity and a warm instance reduce movement but are not durability controls.
- Firestore is off by default. Selecting it requires explicit project/database
  configuration, IAM, retention, and restart acceptance; ambient ADC must never
  silently select or configure persistence.

## Data and tool policy

- Synthetic conversation data only.
- No production member, claim, account, payment, health, or authentication data.
- No raw provider payload, tool argument, or unfiltered tool result in the
  browser, logs, committed fixtures, or handoff.
- Tools are read-only, typed, allowlisted, and scoped to the configured
  synthetic demo dataset. No shell, filesystem, SQL, IAM, credential,
  deployment, or arbitrary HTTP tool.
- Knowledge provenance and approval status are displayed only when emitted or
  joined from an exact configured source manifest. Missing status is unknown.

## Security acceptance

- Native dependency audits have no unmitigated reachable high or critical
  findings.
- Secret and prohibited-content checks pass on the tracked tree.
- Every mutating API validates session, origin, schema, size, state, and
  idempotency.
- Callback authentication, wrong-call delivery, replay, late delivery, and
  terminal-state tests fail closed.
- Security, CORS, cache, and correlation headers pass against the production
  container and deployed service.
- Normal error logs contain no transcript, tool data, credential, provider
  message, or full resource name.
