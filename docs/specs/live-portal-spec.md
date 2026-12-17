# Live portal spec — two seats, real Companion Agent, OOTB widget

Two people hold one long conversation. The caller talks; the agent watches
Google's out-of-the-box `<agent-assist-companion-agent>` widget fill with real
suggestions from a real Companion Agent. Everything real first; anything
synthesized is layered in only after the real path is confirmed working.

## What is already proven

Verified live on 2026-09-04 against the `2` stack (below), not inferred:

- Proactive guidance arrives, and **accumulates** — a card that has matched
  stays in the list on later turns.
- Tool calls arrive with real extracted parameters. Observed:
  `get_member_context` with `inputParameters: {member_id: "M-4471982"}`, and
  `order_new_card` in `state: NEEDS_CONFIRMATION` with a real `answerRecord` —
  the exact shape the widget mounts a confirmation card for.
- The two-seat room already works, with the agent seat on SSE and the caller
  polling, both writing through `POST /api/v1/calls/{id}/messages`.

## The three delivery paths

The single most expensive lesson of this investigation: **suggestions do not
all arrive the same way**, and the one carrying tool calls is not the obvious
one.

| What | How it arrives | Consequence |
|---|---|---|
| Proactive guidance + `toolCalls` | **Pub/Sub**, async | Not visible in the `analyzeContent` response. Requires the Pub/Sub feed to see tools at all. |
| Reactive answer | **Pub/Sub**, async, on the same suggestions topic. The `analyzeContent` call (with `assistQueryParams.isReactiveQuery: true` on the HUMAN_AGENT participant) returns a receipt: an `answerRecord` and an empty `companionSuggestion` | Correlate the push message to the query by `answerRecord`. A profile with no notification topic loses the answer silently — see `docs/research/reactive-copilot-spike.md`. |
| Voice | `BidiStreamingAnalyzeContent`, one stream per participant | Same normalizer, different transport. |

`analyzeContent` does return *some* guidance inline, which is exactly why this
was confusing: the inline response looks like it is working while silently
omitting every tool call. Treat the inline proactive suggestions as
incidental; the Pub/Sub feed is authoritative.

`skillTriggeringEvent` is `CUSTOMER_MESSAGE`, so **only END_USER turns produce
proactive guidance**. An agent-authored turn produces nothing proactive — only
a reactive query does.

## Workflow state is not a Google surface

`workflowState` appears nowhere on Google's wire. The pilot manufactures it:
CES calls back into the pilot's *own* OpenAPI endpoints (`start_workflow`,
`advance_workflow`, `complete_workflow`, `capture_workflow_step`), and the
pilot composes a `WorkflowState` snapshot from a checked-in SOP definition and
appends it to the call's event log.

For this portal that means workflow cannot be "turned on" — it must be built,
and the toolsets must point at *our* service rather than the pilot's. See
phase 3.

## The `2` stack

Created 2026-09-04. The live Optum pilot's own resources were not modified.

| Resource | Id |
|---|---|
| Companion agent | `projects/losoya-demo-1/locations/us/companionAgents/MTQ1Mjc2MjcyMzU0Nzg3MzI4MQ` |
| Conversation profile | `projects/losoya-demo-1/locations/us/conversationProfiles/k5PqJ3dURS2Ri405IzAUxw` |
| Suggestions topic | `projects/losoya-demo-1/topics/optum-financial-aa-pilot-suggestions-2` |
| Lifecycle topic | `projects/losoya-demo-1/topics/optum-financial-aa-pilot-lifecycle-2` |
| Probe subscription | `projects/losoya-demo-1/subscriptions/suggestions-2-probe` (pull) |

The companion agent's config is verified identical to the pilot's, so
behaviour observed here transfers back to the pilot without translation.

Two gotchas recovered while building it, worth keeping:

- `POST .../companionAgents` **creates an empty shell** — every config field in
  the create body is dropped. Config lands only through follow-up `PATCH`
  calls with narrow `updateMask`s (`displayName,description`, `cesToolSpecs`,
  `toolsetTools`, `skillConfigs`), one concern per call.
- `companionAgents` supports `LIST`, which our provisioning reference does not
  currently document.

## Wire details that change the code

**The push envelope uses `suggestionResults`**, not
`humanAgentSuggestionResults`. `provider_events/normalizer.py` already accepts
both.

**One tool call is attached to several guidance cards.** In a single observed
message, `get_member_context` appeared on three separate cards sharing one
`answerRecord` and `createTime`. Rendering must dedupe by `answerRecord` or the
same tool draws three times.

**Guidance goes quiet mid-call.** Across a 14-turn conversation, cards fired on
turns 0–5, then six consecutive turns returned nothing, then one at wrap-up.
Empty is normal and must never clear the panel — the agent seat has to treat
guidance as accumulating state, not as the latest response.

## Design decision: the widget consumes raw, not normalized

The push payload is *already* the shape the OOTB widget wants
(`suggestionResults[].generateCompanionSuggestionsResponse`). Passing it
through `companion_event_v1` and back out through the adapter would lose
fields the widget renders — `inputParameters`, `toolDisplayDetails` — for no
benefit.

So the agent seat carries **both**:

- the normalized `companion_event_v1` events, which the console's own native
  panel already consumes, and
- the untouched provider suggestion payload, agent-only, which the UIM widget
  dispatches straight onto its bus with no translation.

`@gecx/companion-kit/uim`'s adapter stays where it is. Its job becomes
synthesizing widget shapes from console state for the director/fake path —
which is exactly what phase 4 needs — while the real path needs no adapter at
all.

## Work

### Phase 1 — real guidance and tools on the agent seat

1. Stop discarding suggestions in `provider/dialogflow.py`.
   `send_human_message` (`:375-384`) and `reactive_query` (`:339-353`) both
   POST to `participants:analyzeContent` and then return identity only. Return
   the suggestion payload alongside the submission.
2. Ingest the reactive answer **from the Pub/Sub feed**, correlated to the query by
   the `answerRecord` the `analyzeContent` call returned. The inline response
   never carries the answer (corrected 2026-09-04 — `docs/research/reactive-copilot-spike.md`),
   so `kit/inquiry` has to hold the pending record and resolve it on ingress.
3. Ingest the feed through Pub/Sub pull subscriptions (REQ-H4). The
   normalizer, decoder and ingest handler already exist under
   `provider_events/`; pull needs no public endpoint, no tunnel and no GCP
   change.
4. Carry the raw suggestion payload on the agent-visible event stream, per the
   design decision above.
5. Point the backend's provider config at profile `k5PqJ3dURS2Ri405IzAUxw`.

### Phase 2 — the widget in the paired host

6. ~~Render `UimAssistPanel` as the agent seat's panel~~ Done 2026-09-05 as a
   drop-in slot: `CockpitGrid.assistPanel`, chosen by the entry — `join.html`
   drops in the native panel, `join-uim.html` drops in the module. Verified live
   in two browsers (REQ-G3).
7. Dispatch the raw payload onto the widget's bus; dedupe tool calls by
   `answerRecord`; accumulate guidance rather than replacing it.
8. Replace `bootstrapConversation()` in `UimAssistPanel.tsx` with the real
   lifecycle now that a real conversation exists behind the seat. This is also
   what makes the module's own composer work — today its Send throws
   `Invalid conversation ID` and nothing leaves the page (REQ-G4).

### Phase 3 — our own tool service (gates reactive answers, not just workflow)

Companion 2 currently points at the *pilot's* CES app, so its tools execute
against the pilot's deployed service, which resolves a call by member id or
sole active call. Our conversations are not calls it knows, so every tool call
fails. Observed on the Pub/Sub feed:

```
get_member_context  -> {"error":{"code":"INVALID_REQUEST", ...}}
(toolset op)        -> {"errorCode":"FAILED_PRECONDITION",
                        "error":"Error fetching from URL"}
```

The tool *card* still renders — `order_new_card` arrives correctly as
`NEEDS_CONFIRMATION`, reactively as well as proactively — and the reactive agent
answers anyway, grounded on the error. **The empty `companionSuggestion` seen
throughout this investigation was the inline receipt, not a symptom of tool
failure** (corrected 2026-09-04). What phase 3 actually buys is tool results that
are true rather than errors.

9. Push a twin CES app and toolsets from the pilot's committed definition
   (`demo-build/demo-example/03-build/live-companion/configure/tools-app/`), with the OpenAPI server URL pointed at
   this portal's backend, and repoint companion 2's `cesToolSpecs` /
   `toolsetTools` at it.
10. Serve the member-context and policy-search operations against this repo's
    own synthetic data, so tool results succeed.
11. Serve the four workflow operations and synthesize `WorkflowState` from an
    SOP definition owned by this repo.

Steps 9–10 gate reactive answers and clean tool results, so they belong
alongside phase 1 rather than after it. Step 11 is what adds workflow.

#### Companion tools — where this actually stands (2026-09-05)

REQ-C3 is built: `middleware/gateway/src/companion_gateway/companion_tools/` serves all eight
routes at `/api/v1/companion-tools/*` (`identity-probe`, `member-context`,
`find-duplicate-cases`, `order-new-card`, `start/advance/complete-workflow`,
`capture-step`), OIDC-gated to the CES service agent, resolving against this
console's one live call. REQ-E2 is built on top of it: the four workflow
routes compose a `WorkflowStatePayload` from a checked-in SOP catalog and
append it as an agent-only event, reaching the agent seat's SSE the same way
every other assist surface does. 52 backend tests cover the OIDC gate, the
routes, call resolution, and fail-loud composition (`[companion_tools]`
enabled without an audience/service-agent, or without the paired runtime,
refuses to boot).

Step 9 — pushing a twin CES app and repointing companion 2's `cesToolSpecs`
at this backend — is NOT done. Nothing here has been called by the real CES
app yet; "built" means the code and its tests are green, not that a live
tool call has resolved against this backend. Step 10's read tools are served
against a small synthetic member directory (two members) checked into this
repo, not the pilot's data; `optum_financial_policy_search` is intentionally
NOT one of these routes — it is a CES-native `dataStoreAgent` search tool in
the pilot's own companion config, not a BFF operation, so there is nothing
here to proxy it to. Step 11's workflow operations are simplified from the
pilot: presence-only step validation (no per-field record-match rule), and
`complete_workflow` takes the model's stated `last_completed_step_ref` at
face value rather than inferring it from the call's prior snapshot.

### Phase 4 — synthesized layer, only after the above

11. Keep the director bar able to inject any surface the real backend does not
    produce, so a rehearsal can cover the whole widget. This is added last, on
    purpose: it must never be the reason something looks like it works.

## Environments and endpoints

Two kinds of traffic come from Google — Pub/Sub suggestions, and CES calling our
tool endpoints — and they do not have the same constraint.

**Suggestions do not need a public URL.** A Pub/Sub **pull** subscription
delivers the identical payload; only the transport differs. A puller running
inside the backend can hand messages to the same ingress handler the push route
already uses, so localhost development needs no tunnel to get real guidance and
real tool *cards*.

**Tool execution does need one.** CES egresses to whatever URL the app's
OpenAPI definition names, and there is no pull equivalent. Until that URL
resolves to our service, tool calls fail — and by UIM-8, reactive answers stay
empty.

So local development has two tiers, and the first is genuinely useful:

| Tier | Needs | Gets you |
|---|---|---|
| Pull only | nothing external | Two browsers, real conversation, real guidance, tool cards including `NEEDS_CONFIRMATION` |
| Pull + tunnel | a stable tunnel hostname | The above, plus succeeding tool results, reactive answers, and workflow |

### Local development: pull ingest

REQ-H4 is built. Set `CONSOLE_PROVIDER_PULL_SUBSCRIPTIONS` to one or more
`"<kind>:<subscription>"` entries, comma-separated — `kind` is `suggestion` for
the profile's suggestions topic or `conversation` for its lifecycle topic,
since a pulled message carries nothing else that tells them apart:

```
CONSOLE_PROVIDER_PULL_SUBSCRIPTIONS="suggestion:projects/p/subscriptions/a,conversation:projects/p/subscriptions/b"
```

`ProviderPullIngress` (`middleware/gateway/src/companion_gateway/provider_events/pull.py`) long-polls
each subscription over plain `httpx` REST calls against
`pubsub.googleapis.com`, authenticated with the same ADC token source
`provider/dialogflow.py` uses — no `google-cloud-pubsub` dependency. Each
pulled message is wrapped in a `PubSubEnvelope`, decoded, and handed to
`ProviderEventApplication.ingest`. A message is acknowledged only once `ingest` returns without
raising; a failed delivery is left unacked for Pub/Sub to redeliver. Empty
means off. Requires the provider placeholders (project/location/profile) to be
filled in — refuses to boot otherwise, and refuses a subscription from a
project other than the configured provider's.

### Keeping a dev URL out of production

The failure to design against is shipping a CES app whose tools point at a
laptop. It is silent — the app pushes fine and only shows up later as failing
tool calls. Three rules prevent it:

1. **The base URL is named configuration, never a literal in a committed
   resource file.** The CES app definition takes it from the environment
   being deployed.
2. **Each environment owns its own CES app and pull subscriptions.** The `dev`
   app points at the tunnel hostname, `prod` at the Cloud Run URL. Switching environments is
   never an edit to a shared resource, so there is no shared file to forget.
3. **The tooling refuses a loopback or private-network URL** when pushing a CES
   app, and names the offending value. Failing
   loudly at push time is the whole point — the alternative is a demo that
   boots looking correct.

Cloud Run is the production target and matches the pilot exactly, including the
OIDC audience being the service URL. A tunnel hostname works identically for
dev as long as the audience is set to that hostname.

### The dev ingress, as built (2026-09-05)

| | |
|---|---|
| Hostname | `https://gecx-aa.losoapps.com` → `http://localhost:8181` |
| Scope | ingress `path: ^/api/v1/companion-tools/` — nothing else on the backend is public |
| OIDC audience for the dev CES app | `CONSOLE_COMPANION_TOOLS_AUDIENCE=https://gecx-aa.losoapps.com` is the toolset **server URL**; CES mints each call's ID token with `aud` = server URL **+ the operation path** (confirmed live 2026-09-05, UIM-58), so the verifier composes the expected audience per route. Python-sandbox tools send no token at all (UIM-57) — the twin app is OpenAPI-only for that reason |
| Managed by | `gecx-tunnel` in loso-skills (`skills/execution/gecx-tunnel`); every write backs up the tunnel config, diffs, confirms, re-verifies |
| Companion edits | `companion-cli` from `aa-engineering` (`skills/engineering/aa-engineering`): install with `uv tool install --editable /Users/loso-mac/devdrive/Projects/.agents/skills/aa-engineering`; inspect wiring, export, preview and publish one concern per mask, then verify changed concerns by fresh GET. Keep authored definitions and release captures in the consuming repository. |

Verified from the public internet: a scoped path returns FastAPI's own JSON 404
(`{"detail":"Not Found"}` — the route is REQ-C3, not yet built), while
`/api/readyz` returns the tunnel's empty catch-all 404. The request crosses the
tunnel; the scope holds.

Suggestions still arrive over Pub/Sub pull; the tunnel exists only for CES to
call the tool endpoints once REQ-C3 lands and the twin CES app points here.

## Risks

- **Push needs a public endpoint.** Tunnel or deploy. The pull→POST bridge
  removes this from the critical path for local work but is not a production
  answer.
- **Confirmation gate has no backend.** `POST /api/v1/kit/gate` returns
  `501 GATE_CONFIRMATION_UNSUPPORTED`. `NEEDS_CONFIRMATION` will render, but
  pressing confirm has nowhere to go until that route is implemented.
- **Shared CES tool service.** Until phase 3, tool calls against the pilot's
  deployed service return errors (proven, not predicted — see phase 3), so tool
  results are error-shaped and any answer grounded on them may state a
  fabricated explanation for the failure. Reactive answers themselves still
  arrive — the earlier claim that failing tools suppress them was wrong.
  Concurrent use of the pilot and this portal can also cross wires.
- **`v1/` is a live Google path.** The widget's bundles are deployed to at
  will and are not pinned.
