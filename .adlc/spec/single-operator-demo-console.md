# Single-operator Agent Assist demo console

Scope update, 2026-08-28: this remains the standalone interaction specification.
The proposed [single-room host](single-room-customer-leave-behind.md) adds paired
customer use without removing standalone mode. The
[BFF extraction](optum-companion-bff-extraction.md) owns the shared
implementation path and supports an in-memory default plus an explicit
Firestore durability profile. Global exclusions below do not apply to that new
paired scope; no new implementation is claimed here.

## Summary

Create one React/FastAPI application that a single presenter can use to start,
conduct, inspect, end, and reset a real Google Agent Assist conversation. The
presenter controls both Caller and Agent input from one browser. The application
shows the human transcript and the private assistance intended for the Agent.

The product reuses the provider and presentation semantics proven in the Optum
paired portal, but it does not reuse that portal's participant model. There is
no lobby, tenant selection, Caller account, Agent account, role claim,
availability, offer, routing, feedback form, PilotInstance, or second browser.

## Consumer and job

The consumer is one authenticated demoer who needs to demonstrate Agent Assist
quickly against a configured conversation profile. The primary job is to
observe what the attached Agent Assist and Companion resources actually emit,
not to simulate contact-center workforce behavior.

## Product surface

One page contains:

- a compact header with configuration status and Start, End, and Reset actions;
- a shared transcript labeled by Caller and Agent speaker;
- a text composer with explicit **Send as Caller** and **Send as Agent** actions;
- voice controls defined by the voice specification;
- an Agent workspace for proactive guidance, reactive answers, citations,
  suggested replies, summaries, sentiment, typed tool activity, safe knowledge
  provenance, truncation, and provider failure state; and
- an event/status rail for call lifecycle and connection health, not raw
  provider payloads.

The page must remain usable at a laptop presentation width. Mobile support is
not an initial acceptance target.

## Lifecycle

States are `idle`, `starting`, `active_text`, `active_voice`, `ending`,
`ended`, and `failed`.

- Start is accepted only from `idle`, `ended`, or a recoverable `failed` state.
- Modality is selected before Start and does not change during a conversation.
- At most one active conversation exists per application process.
- A duplicate Start returns the active conversation rather than creating a
  second provider conversation.
- End is idempotent and attempts provider cleanup before local terminal state.
- Reset is available only when no active provider call remains. It clears
  display state and creates no provider resource by itself.
- A server restart terminates the demonstration. Reload reconnects to an active
  in-process call when the opaque browser session still matches; otherwise the
  UI explains that the call ended and offers Reset.

## State and identity

- The application has no account database or product login.
- Local development is loopback-only.
- Cloud deployment is private by default and relies on the deployment edge for
  operator authentication.
- After edge authentication, the server issues an opaque, secure, HTTP-only,
  same-site browser session used only to bind the presenter to the active call.
- In-memory state is the first-release default because the leave-behind is one
  process, one room, and one active call. A process replacement resets the
  room; Cloud Run scaling and affinity reduce movement but do not make state
  durable. Firestore is available only through explicit configuration when
  restart recovery or retained history is required.

## Configuration

Typed checked-in configuration owns stable behavior:

- Google Cloud project and Agent Assist location placeholders;
- conversation profile reference placeholder;
- allowed deployment origin;
- text and voice feature enablement;
- maximum turn size, call duration, and request rate;
- one-instance/one-call deployment limits; and
- safe UI feature toggles for supported Agent Assist surfaces.

Secrets, credentials, private endpoints, and real resource identifiers remain
outside Git. Configuration readback must show the effective non-secret values
without exposing full provider resource names to the browser.

## Agent Assist fidelity

The backend-to-browser contract preserves, when emitted:

- guidance instructions and suggested actions;
- proactive and reactive suggested replies;
- reactive answers and safe citations;
- smart replies and sentiment;
- summary status and content;
- typed tool execution status and safe errors;
- knowledge sources exactly as the wire grounds them (title, link, snippet)
  — the wire carries no provenance or approval metadata, and results are
  treated as real; demo-data disclaimers are portal chrome (decision
  2026-08-27);
- provider status, unsupported content, and truncation; and
- stable delivery identity distinct from changing content identity.

The UI does not invent missing data, rewrite provider content, infer knowledge
approval, or treat provider failures as empty results.

## Explicit exclusions

- application users, participant accounts, RBAC, tenant administration;
- lobby, role claims, agent presence, offers, acceptance, queues, or routing;
- multiple concurrent calls or Cloud Run instances;
- customer fixtures, production member data, or customer-branded knowledge;
- write-capable business tools;
- feedback/UAT workflow;
- telephony/PSTN in the first release; and
- a generalized scenario or evaluation harness.

## Overall acceptance

1. A fresh clone can run `make sync`, `make check`, `make ci`, and `make dev`
   after the first application slice is implemented.
2. One real text conversation passes the text specification.
3. One real voice conversation passes the voice specification.
4. The production container and private Cloud Run deployment pass health,
   readiness, headers, exact configuration readback, and rollback checks.
5. No customer configuration, secret, raw provider payload, or full provider
   resource name appears in the repository, browser contract, or normal logs.
6. A new machine can clone canonical remote `main` and resume from the active
   run without the prior conversation history.
