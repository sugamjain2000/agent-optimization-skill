# Provider contract

What Google does: the Dialogflow **Companion Agent API and Pub/Sub behaviour**
(`participants:analyzeContent`, `companionAgents`, the suggestions/lifecycle
topics) and the **`<agent-assist-companion-agent>` UI module's** own rendering
and connector rules. Both halves are Google's — this page records what they
*do*, never what this repo does about it. That is `gateway-requirements.md`
(the Python gateway) and `frontend-requirements.md` (the TypeScript client kit
and React hosts).

This is a split of `docs/requirements/register-history.md` (995 lines, 78 EARS rows) plus
`docs/reference/qa-log.md`'s `UIM-n` findings that state a Google behaviour rather than
ours. Original REQ ids are kept; a row whose text mixed a Google fact with an
obligation on us was split, and the non-contract half lives in the sibling
register under `REQ-xx-r` (gateway) or `REQ-xx-f` (frontend), cross-referenced
below as **Split sibling**. A `Depends on` line points the other direction —
from a row in this register a gateway/frontend row rests on.

**Status** vocabulary is `docs/requirements/register-history.md`'s own, kept unchanged for
every carried-over row: **Verified** (reproduced against live infrastructure
in this repo's own investigation), **Corrected** (a claim once written down,
believed, and wrong — kept visible because the wrong version is what someone
re-derives otherwise), **Built** (code/behaviour believed true but not
independently exercised live), **Not built**, **Blocked**. No row's status is
raised above what its own evidence supports.

**Evidence class**, new in this split, grades *how* a row was settled —
independent of Status, most to least authoritative:

- **harness** — a named, re-runnable script in this repo (`docs/research/reactive-companion/*.py`,
  `aa-companion-profile-runner.md`'s driver). Proof cell names the script.
- **probe** — a one-off hand measurement against real infrastructure
  (`losoya-demo-1`, profile `optum-financial-pilot-2`, or the live UI module),
  recorded in `docs/reference/qa-log.md` or `docs/requirements/register-history.md` but not wired into a
  repeatable script. Proof cell names the date and what was run.
- **library-types** — read from `docs/reference/google-ui-modules/*.md`, this repo's machine-derived
  read of the module's own minified bundle (`shape-reference.md` parses
  `v1companion.js`'s `prototype.l()` field declarations directly; the other
  `docs/reference/google-ui-modules/` files trace behaviour from the same bundles). Proof cell names
  the file.
- **docs** — read from a pilot document or a Google skill reference, not
  reproduced against this repo's own live infrastructure. Proof cell says so
  explicitly.
- **unmeasured** — believed, never reproduced. None of the rows below need
  this status; where a row's own evidence is thin, it is flagged in *Known
  but untested* rather than invented past what was actually run.

The [requirements index](README.md) identifies each register’s owner. Current
status and evidence remain in the individual rows below.

**How to trace a failure**: start from the symptom in the UI, find the
`frontend-requirements.md` row that names that surface, follow its `Contract`
column to the `gateway-requirements.md` row that produces the data it renders,
follow *that* row's `Relies on` to the row here that states what Google
actually does, and check this row's own evidence date against
`docs/reference/qa-log.md`'s matching `UIM-n` entry — if the platform's behaviour has
drifted since that date, this row (not the code) is what's stale.

---

## A · Suggestion delivery

**REQ-A1** · Verified · probe
WHEN an `END_USER` message is submitted to `participants:analyzeContent`,
the Companion Agent SHALL publish proactive guidance, including any tool
calls, to the conversation profile's suggestions topic.
*Evidence:* 4-turn conversation on profile 2, pull subscription on the
suggestions topic — 4 push messages, 6 guidance cards carrying tool calls.
Also observed end to end in the two-browser portal, 2026-09-05.

**REQ-A2** · Corrected · probe
IF suggestions are read only from the `analyzeContent` response body, THEN
the reader SHALL receive guidance with every tool call omitted, and no error.
*Evidence:* 14-turn SOP conversation read inline, then the same shape read
over push — 0 tool calls inline across 14 turns; 6 over push.

**REQ-A3** · Corrected · live gRPC & WebChannel verification (2026-11-10)
WHEN a `HUMAN_AGENT` reactive query is submitted, the gateway SHALL invoke
`Participants.StreamingReactiveCompanionSuggestions` over gRPC (or regional
WebChannel without a `$rpc/` path prefix) rather than `Participants.AnalyzeContent`
with `assistQueryParams.isReactiveQuery: true`, which Dialogflow rejects with
`400 INVALID_ARGUMENT` (`is_reactive_query is not supported in AnalyzeContent.
Use StreamingReactiveCompanionSuggestions instead.`).
*Evidence:* live verification on 2026-11-10 — unary `AnalyzeContent` with
`isReactiveQuery: true` returns HTTP 400 `INVALID_ARGUMENT`; gRPC
`Participants/StreamingReactiveCompanionSuggestions` streams `responseChunk`,
`intermediateToolCallEvents`, `answerRecord`, and `reactiveModeFinalResponse`,
and regional WebChannel `POST https://{location}-dialogflow-webchannel.googleapis.com/google.cloud.dialogflow.v2beta1.Participants/StreamingReactiveCompanionSuggestions/channel?VER=8&MODE=init...`
returns HTTP 200 (whereas prefixing `$rpc/` returns HTTP 404).

**REQ-A4** · Verified · probe
WHILE `skillTriggeringEvent` is `CUSTOMER_MESSAGE`, the Companion Agent SHALL
emit proactive guidance only for `END_USER` turns.
*Evidence:* every agent-authored turn in a 14-turn run returned 0 guidance.

**REQ-A5** (contract half; split sibling `REQ-A5-r` in `gateway-requirements.md`) · Verified · docs
The Companion Agent's push envelope SHALL name its suggestion array
`suggestionResults`; its inline `analyzeContent` response SHALL name the
identical shape `humanAgentSuggestionResults`.
*Evidence:* `docs/reference/qa-log.md` UIM-4.

**REQ-A6** · Built · docs (pilot)
WHERE push delivery is used, the conversation profile SHALL set
`messageFormat: JSON`, because the Companion payload is a protobuf field the
public client library cannot deserialize.
*Evidence:* `docs/reference/qa-log.md` UIM-6, "confirmed (pilot)" — a pilot document
observation, not reproduced against this build's own live infrastructure.

## B · Conversation behaviour

**REQ-B1** · Verified · probe
WHEN a caller states a member id together with an account, card, funds, or
claim issue, the Companion Agent SHALL emit "Start of call: pull up the
member" and invoke `get_member_context`.
*Evidence:* tool call present on the push feed with `inputParameters: {member_id}`.

**REQ-B2** · Verified · probe
WHEN a caller reports a declined card, the Companion Agent SHALL emit
"Declined card: get the facts first".
*Evidence:* live 2026-09-05 two-browser run — fired after turn 1, carrying a
suggested reply, a suggested action, and a `get_member_context` tool card.

**REQ-B3** · Verified · probe (weak — see *Known but untested*)
WHEN a caller asks about card status, activation, reissue, or a
documentation-linked suspension, the Companion Agent SHALL emit "Card status
and suspension: where it stands now".
*Evidence:* the "Conversations that work today" table entry only; no dated
live-run transcript exists for this exact title beyond it.

**REQ-B4** · Verified · probe
WHEN a caller confirms resolution, or the interaction indicates a supported
follow-up remains, the Companion Agent SHALL emit "Wrap-up: summarize" and
MAY propose `order_new_card`.
*Evidence:* `order_new_card` arrived as `NEEDS_CONFIRMATION`; a mid-call
request for the same action does not trigger it. On the 2026-09-05 portal run
the wrap-up card fired but `order_new_card` was not proposed — "may propose"
is literal.

**REQ-B5** · Verified · probe (reconfirmed by UIM-35)
WHILE a conversation continues past the point where its matching conditions
have already fired, the Companion Agent SHALL return turns carrying no
guidance at all.
*Evidence:* cards on turns 0–5 of a 14-turn call, then six consecutive empty
turns, then one at wrap-up. Silence is normal, not failure — the fact
`REQ-B6-r`/`REQ-B6-f` (gateway/frontend) build their accumulate-don't-clear
behaviour on.

**`provider-reissues-every-contributing-guidance-card-on-tool-turns`**
(UIM-74, UIM-78) · Verified · probe
WHEN the Companion Agent runs a tool on a caller turn, it SHALL re-emit
every guidance card whose instruction contributed as a NEW
`proactive_guidance` surface — a fresh `guidanceId`, the same `title` (the
YAML card's `displayName` / `instructionSource.playbookName`) — usually
carrying an empty or stale `suggestedReply`.
*Evidence:* UIM-74 (`order_new_card` rode each new guidance card as a
`NEEDS_CONFIRMATION` copy long after it had completed) and UIM-78 (the
provider judges card conditions over the whole conversation, re-firing
earlier cards under new guidance ids). UAT run 3 (2026-09-07, Cymbal Health
YAML v1) ended a four-turn call with the native panel holding four "Claim
documentation: what's missing" cards, two "Confirm before a consequential
action" cards, one Wrap-up, and one identity card — one new
`proactive_guidance` surface per contributing card, per tool-running turn.
*Contract:* `frontend-requirements.md` `REQ-B6b-f` folds these back to one
card per title.

## C · Tool execution

**REQ-C1** · Verified · probe + docs (UIM-7)
WHEN the Companion Agent invokes a tool, it SHALL execute server-side against
the CES app's configured endpoint and deliver `toolCall` and
`toolCallResult` on the push feed.
*Evidence:* `docs/reference/qa-log.md` UIM-7 (confirmed) — a companion's tools execute
against whatever service its CES app points at; REQ-A1's push evidence and
the live `POST /api/v1/companion-tools/member-context 200` run (2026-09-05,
see `gateway-requirements.md` `REQ-C3-r`) show the delivery and server-side
execution.

**REQ-C2** · Corrected · harness (`docs/research/reactive-companion/e10_reactive_tools.py`)
IF the CES app's endpoint does not own the conversation, THEN tool calls
SHALL return an error result, and the reactive answer SHALL still be produced
— grounded on that error.
*Evidence:* `{"error":{"code":"INVALID_REQUEST"}}` still delivered as a
`toolCallResult` on a reactive answer that arrived normally.

**REQ-C4** · Verified · probe
WHEN a tool's `confirmationRequirement` is `REQUIRED`, the `toolCall` SHALL
arrive with `state: NEEDS_CONFIRMATION` and no result.
*Evidence:* `order_new_card`, with real `answerRecord` and extracted
`member_id`.

**REQ-C5** (contract half, `same-tool-call-attached-to-several-cards`; split
siblings `REQ-C5-r`/`REQ-C5-f`) · Verified · probe (UIM-10)
The same tool call SHALL be attached to several guidance cards, sharing one
`answerRecord` and `createTime`.
*Evidence:* `get_member_context` appeared on three cards in a single push
message, sharing one `answerRecord` and `createTime`. Seen live 2026-09-05:
two identical rows on the wrap-up card, five in Tool history, before dedupe.

**`confirm-suggestion-input-executes-pending-tool`** (UIM-45; underlies
REQ-C6a, REQ-I10) · Verified · probe
WHEN `suggestionInput: {action: "CONFIRM", answerRecord, parameters}` is
posted to `analyzeContent` for a `NEEDS_CONFIRMATION` tool, the Companion
Agent SHALL execute it and publish the result to the suggestions topic; the
confirm response body itself SHALL be empty.
*Evidence:* `order_new_card` came back `NEEDS_CONFIRMATION` from a reactive
turn; the CONFIRM POST returned `200 {}` and the tool then executed,
publishing its result to the feed.

**`proactive-confirm-publishes-no-completed-tool-call`** (UIM-72; rationale
for `REQ-C6b-r`) · Verified · probe
WHEN a `NEEDS_CONFIRMATION` tool reached on the *proactive* path is
confirmed, the Companion Agent SHALL execute the tool but SHALL publish no
`COMPLETED` `toolCall` afterward — unlike the reactive path (UIM-45), which
republishes the result.
*Evidence:* the BFF's tool route logged the `200`; the next delivery was a
`summary`; two further caller turns carried no `order_new_card` result.

**`empty-inline-suggestion-is-not-a-failure-signal`** (UIM-8) · Corrected · probe
An empty inline `companionSuggestion: {}` is NOT a failure signal — it is
what every reactive response looks like inline, tool failures or none.
*Evidence:* a companion with every tool stripped returns the identical empty
inline body, and answers normally on the feed. Previously read as "failing
tools starve the reactive agent."

**`tool-card-renders-even-when-result-is-error`** (UIM-9) · Verified · probe
The tool card SHALL render correctly even when the result underneath it is
an error.
*Evidence:* `order_new_card` arrived as a well-formed `NEEDS_CONFIRMATION`
card whose result was a failure.

**`tool-identity-is-asymmetric-by-source`** (UIM-11) · Verified · docs (pilot)
A `cesToolSpecs` tool SHALL populate `cesTool`; a `toolsetTools` operation
SHALL send an empty `tool` and put the operation id on `action`.
*Evidence:* `docs/reference/qa-log.md` UIM-11, confirmed (pilot).

**`ces-tool-specs-only-resolves-short-tool-ids`** (UIM-12) · Verified · docs (pilot QA-8)
`cesToolSpecs` SHALL only resolve `apps/*/tools/*` (id ≤ 36 chars); a
toolset path there SHALL return `400 INVALID_ARGUMENT`.
*Evidence:* `docs/reference/qa-log.md` UIM-12, confirmed (pilot QA-8).

**`context-session-id-is-a-constant-without-a-flag`** (UIM-13) · Verified · docs (pilot)
`$context.session_id` SHALL resolve to the constant `tool-execution-session-id`
for every companion tool call, on both sandbox and native OpenAPI
transports, unless the `companion_agent_context_reference` project flag is
set.
*Evidence:* `docs/reference/qa-log.md` UIM-13, confirmed (pilot).

**`sandbox-tool-calls-carry-no-auth-header`** (UIM-57; a python-sandbox
`cesToolSpecs` tool) · Verified · probe
A python-sandbox tool call SHALL arrive at the configured endpoint with no
`Authorization` header at all — it can never satisfy an OIDC gate.
*Evidence:* live 2026-09-05, Google egress (`192.178.9.x`) hit
`/member-context?session_id=tool-execution-session-id`; the BFF's rejection
log read `no Authorization header aud=None iss=None email=None`.

**`toolset-oidc-audience-is-the-operation-url`** (UIM-58; an OpenAPI toolset
with `serviceAgentIdTokenAuthConfig`) · Verified · probe
An OpenAPI toolset call's minted Google ID token SHALL carry `aud` equal to
the **operation URL** (server URL + request path, no query string), not the
toolset's server URL.
*Evidence:* live token claims 2026-09-05: `iss=https://accounts.google.com`,
`email=service-998027031353@gcp-sa-ces.iam.gserviceaccount.com`,
`aud='https://gecx-aa.losoapps.com/api/v1/companion-tools/find-duplicate-cases'`
for a toolset whose server URL is `https://gecx-aa.losoapps.com`.

**`data-store-backs-only-one-search-engine`** (UIM-56) · Verified · probe
A Discovery Engine data store SHALL back only one search engine; attaching
it to a second (a `SOLUTION_TYPE_SEARCH` engine when it already backs a
`SOLUTION_TYPE_CHAT` one) SHALL fail with `400 FailedPrecondition`.
*Evidence:* twinning the pilot's tools app failed on
`optum_financial_policy_search`, a native `dataStoreTool`; `cxas push`'s bulk
import swallowed the failure and reported success. Found 2026-09-05.

## Tool call re-attachment and the module's own Tool history

Four provider/module facts that any Tool-history rendering (native or the
Google widget) has to design around — none of them are bugs in this repo.

**`module-keeps-its-own-unbounded-tool-history`** (UIM-66) · Verified · probe
The `<agent-assist-companion-agent>` module SHALL keep its own Tool history
and SHALL append every tool call it is sent, with no dedupe of its own.
*Evidence:* one live `get_member_context`, re-dispatched on every assist-state
change, became eleven history rows and two chips on one card.

**`module-tool-history-reads-last-guidance-only`** (UIM-69) · Verified · probe
The module's Tool history SHALL read tool calls from the *last* guidance of
a pushed response only — a tool call riding an earlier guidance in the same
push SHALL not reach history.
*Evidence:* probed live against the 2026-09 module build: two guidances
carrying one tool call each — only the second landed in Tool history.

**`module-tool-history-keyed-by-answer-record-needs-a-result`** (UIM-73) · Verified · probe
The module SHALL key Tool history by the tool call's `answerRecord`, and
SHALL list a call only once it carries a `toolCallResult`; a call with none
SHALL render as a pending action with a Run button instead.
*Evidence:* two tool calls sharing one record on one card produced one row
(last wins); the same two with distinct records produced two rows; a call
with no `toolCallResult` never reached Tool history.

**`provider-reattaches-tool-call-frozen-at-original-state`** (UIM-74) · Verified · probe
The Companion Agent SHALL re-attach a tool call to every later guidance
card, frozen at its *original* state — a completed call SHALL keep riding
new cards as `NEEDS_CONFIRMATION`.
*Evidence:* `order_new_card` rode each new guidance card as a
`NEEDS_CONFIRMATION` copy long after it had completed.

**`module-tool-history-mislabels-errors-as-success`** (UIM-55; rationale for
`REQ-C7-f`) · Verified · probe
The module SHALL label an error-bodied `toolCallResult` "Success" /
Completed in Tool history — it treats any result as success. This is the
module's own rendering choice; nothing on this repo's side can correct it.
*Evidence:* re-confirmed 2026-09-05 with tool calls the BFF answered `401`:
the guidance text said "the tool call was unsuccessful" while the module's
Tool history row said Success.

## D · UI module rendering rules

**REQ-D1** (contract half, UIM-25; split sibling `REQ-D1-f`) · Verified · probe
The module's event bus SHALL be exactly `window._uiModuleEventTarget`;
events dispatched on `document` or `window` SHALL be ignored in complete
silence, with no error and no warning.
*Evidence:* `docs/reference/qa-log.md` UIM-25.

**REQ-D2** (`tool-card-mounts-only-on-needs-confirmation`; UIM-26) · Corrected
· probe + library-types (`docs/reference/google-ui-modules/ui-module-payloads.md` "Tool card" row)
A tool card SHALL mount if and only if `toolCall.state` is
`NEEDS_CONFIRMATION`; `TRIGGERED` SHALL never mount a card, in any
combination.
*Evidence:* `docs/reference/qa-log.md` UIM-26; `docs/reference/google-ui-modules/ui-module-payloads.md`:
"Tool card | `toolCall.state: "NEEDS_CONFIRMATION"` and a nested
`toolCall.answerRecord`" / "Failed tool | ... `toolCall.state` must be
`NEEDS_CONFIRMATION`, not `TRIGGERED`". A source-level answer stating
otherwise was wrong and had produced a real bug — in-flight tools rendered
nothing.

**REQ-D3** (contract half, `suggestion-requires-non-empty-answer-record`;
UIM-30; split sibling `REQ-D3-f`) · Verified · library-types
Every suggestion SHALL carry a non-empty `answerRecord`, checked before any
content is read.
*Evidence:* `docs/reference/google-ui-modules/ui-module-payloads.md` "Where suggestions live":
`.answerRecord — required, non-empty, checked before content is read`;
`docs/reference/qa-log.md` UIM-30.

**`response-envelope-is-nested-under-payload`** (UIM-28) · Verified · library-types
The reactive response envelope SHALL be nested —
`{conversationName, payload: {nonce, response}}` — never a bare `{response}`.
*Evidence:* `docs/reference/qa-log.md` UIM-28.

**`suggested-reply-and-action-are-plain-strings`** (UIM-29) · Verified · library-types
`suggestedReply` and `suggestedAction` SHALL be plain scalar strings, not an
object.
*Evidence:* `docs/reference/google-ui-modules/shape-reference.md`: class `yN`, fields
`suggestedAction` / `suggestedReply` both `scalar`; `docs/reference/qa-log.md` UIM-29
("the obvious `{text: "..."}` renders `[object Object]`").

**`decoded-fields-are-not-necessarily-rendered`** (UIM-31) · Verified · library-types
`sentiment` and `translation` SHALL be fully decoded from the wire by the
module's own deserialiser and SHALL never be drawn on screen.
*Evidence:* `docs/reference/qa-log.md` UIM-31 — presence in the bundle proves nothing
about what reaches a screen.

**`no-markdown-rendering-path-in-the-module`** (UIM-33) · Verified · library-types
The module SHALL provide no markdown rendering path; text must already be
flattened before dispatch.
*Evidence:* `docs/reference/qa-log.md` UIM-33.

**`unknown-fields-are-silently-dropped-by-the-deserialiser`** (UIM-27;
rationale for `REQ-D5-f`) · Verified · library-types
The module's deserialiser SHALL copy only a class's own declared fields and
SHALL silently discard everything else — a misspelled or invented field
never raises, it vanishes and the component renders empty.
*Evidence:* `docs/reference/google-ui-modules/shape-reference.md`'s own governing note: "the
deserialiser copies only the fields a class declares and discards the rest
silently"; `docs/reference/google-ui-modules/ui-module-payloads.md` repeats the same rule;
`docs/reference/qa-log.md` UIM-27.

**REQ-D6** (contract half, UIM-64/UIM-65; split sibling `REQ-D6-r`) · Corrected · probe
Delivery-routing metadata (`originatingParticipant`, `participant` beside
`suggestionResults`), the lifecycle topic's `CONVERSATION_STARTED`, and
per-result generator answers (`suggestionResults[].generateSuggestionsResponse.generatorSuggestionAnswers`)
SHALL all arrive on the same feed as guidance, and none of them is
"unsupported content."
*Evidence:* `docs/reference/qa-log.md` UIM-64 (ten false "Unsupported content" notices
on one call), UIM-65 (the three live shapes tripping the false classifier,
found via a key-names-only fall-through log).

**`module-example-prompts-and-cdn-path-are-unpinned`** (UIM-32, UIM-34;
rationale for `REQ-G15-f`) · Verified · probe
The reactive composer SHALL hardcode three billing-sample example prompts as
a module-scope variable reachable through no attribute, event, or connector
key, suppressible only by a CSS rule on `.suggestion-subtitle`; the module's
own CDN path (`https://www.gstatic.com/agent-assist-ui-modules/v1/`) SHALL
be a live path Google deploys to at will, not a frozen pin, with minified
identifiers that are not API and change every build.
*Evidence:* `docs/reference/qa-log.md` UIM-32 (CSS-suppression liveness check re-run 4s
after ready, 2026-09-05, confirmed matching), UIM-34.

**`module-composer-requires-a-real-connector-conversation`** (UIM-54) · Verified · probe
The module's own composer SHALL be inert (`Uncaught Error: Invalid
conversation ID`, no request leaves the page) unless its connector owns a
real, non-synthetic conversation; Enter SHALL not submit in that composer,
only the Send button.
*Evidence:* `docs/reference/qa-log.md` UIM-54, observed live 2026-09-05.

**`text-input-companion-query-is-not-a-real-field`** (UIM-22) · Corrected · probe
`textInput.companionQuery` is NOT a real Dialogflow field — it is
UI-module-internal vocabulary; sending it SHALL return
`400 INVALID_ARGUMENT: Empty text input`.
*Evidence:* `docs/reference/qa-log.md` UIM-22.

**`human-agent-inquiry-prefix-is-not-the-reactive-trigger`** (UIM-23) · Corrected · probe
`HUMAN_AGENT_INQUIRY:` is a kit-layer convention, not what triggers a
reactive query — `isReactiveQuery` is.
*Evidence:* `docs/reference/qa-log.md` UIM-23.

**`reactive-query-not-persisted-no-messages-get`** (UIM-24) · Verified · probe
A reactive query's message SHALL NOT be persisted to the conversation
transcript, and Dialogflow v2beta1 SHALL expose no `messages.get` — only
`messages.list`.
*Evidence:* `docs/reference/qa-log.md` UIM-24.

**REQ-I14** · Verified · probe
IF `disabled-features` is set to every value the widget accepts except
`COMPANION_AGENT`, THEN the rendered element SHALL be unchanged; only the
Summary tab is gated, and by conversation-profile capability rather than by
the attribute.
*Evidence:* two instances mounted side by side rendered the same proactive
panel and the same three tabs.

## E · Workflow

**REQ-E1** (contract half, `workflow-state-is-not-a-google-wire-field`;
UIM-14; split sibling `REQ-E1-r`) · Corrected · probe
The configured integration SHALL treat canonical `workflow.update` events as
gateway-owned; observed provider deliveries do not establish provider-origin
workflow progression.
*Evidence:* `docs/reference/qa-log.md` UIM-14 and gateway `REQ-E2-r` describe the owned
workflow operations. The previous wording “nowhere on Google’s wire” was too
broad: [the module schema](../reference/google-ui-modules/workflows.md) accepts `workflowState`,
and [saved UI proof](../reference/google-ui-modules/ui-module-payloads.md) records its rendering.
Module input support and provider emission are separate facts.

**REQ-E2** (contract half, `toolset-must-declare-session-header-or-422s`;
UIM-62; split siblings `REQ-E2-r`/`REQ-E2-f`) · Corrected · probe
A toolset operation SHALL receive `X-CES-Session-Id` only if its schema
declares it required; an operation that declares it `required: false` with
no `x-ces-session-context` SHALL receive nothing, making the call
unattributable and 422-ing with a body CES never surfaces.
*Evidence:* the workflows toolset's `start-workflow` reached the BFF
authenticated and died on validation silently; fixed by copying the header
block from the context toolset. After the fix: `start-workflow`,
`advance-workflow`, `capture-step` all `200` live, 2026-09-05.

## F · Provisioning

**REQ-F1** · Corrected · harness (`docs/research/reactive-companion/p6_create_body.py`)
WHEN a companion agent is created by `POST` with a populated body, the
service SHALL persist that configuration.
*Evidence:* create carrying `skillConfigs`, `cesToolSpecs` and
`toolsetTools`, then `GET` — all three present on the fetched resource. An
empty body still returns `400 The companion_agent field must be set`.

**REQ-F2** · Verified (external tool: `companion-cli` in loso-skills) · docs/probe
Configuration SHALL be applied by `PATCH` under a narrow `updateMask` per
concern; a broad mask with a partial body erases the omitted fields.
*Evidence:* four separate patches produced a config verified byte-identical
to the live pilot's. Enforced in `companion-cli` (loso-skills), outside this
repo — there is no `updateMask` code or test in this repo.

**REQ-F3** · Verified · probe
A second conversation profile SHALL be able to attach an existing companion
agent with its own notification topics, leaving the original profile
untouched.

**`invalid-update-mask-enumerates-valid-paths`** (UIM-48) · Verified · probe
`PATCH ...companionAgents/x?updateMask=nope` SHALL return a 400 naming the
complete mutable surface: `skill_configs, toolset_tools, ces_tool_specs,
ces_app_specs, ces_workflow_specs, companion_agent_workflow_specs,
display_name, description` — including two workflow-spec fields not
otherwise documented.
*Evidence:* `docs/reference/qa-log.md` UIM-48.

**`unknown-nested-patch-fields-are-silently-dropped`** (UIM-49) · Verified · probe
An unknown *nested* field on `PATCH` SHALL be silently dropped (200, field
gone) while an unknown *top-level mask path* SHALL be rejected; a
wrong-type value at a path SHALL be a positive existence test — a 400 naming
the proto type proves the field exists, a 200 proves it does not.
*Evidence:* `docs/reference/qa-log.md` UIM-49 — this is how `guidanceSkillConfig.dataStoreAgent`
and `cesAppSpecs` were confirmed without documentation.

**`skill-config-has-exactly-two-fields-no-reactive-skill`** (UIM-50) · Verified · probe
`CompanionAgent.SkillConfig` SHALL hold exactly two fields —
`skillTriggeringEvent` and `guidanceSkillConfig`; `SkillTriggerEvent` SHALL
accept only `CUSTOMER_MESSAGE` and `AGENT_MESSAGE`; a second entry of the
same type SHALL be rejected (`400`); `AGENT_MESSAGE` SHALL NOT enable or
change reactive behaviour.
*Evidence:* `docs/reference/qa-log.md` UIM-50 — nine other plausible names rejected.

**`public-discovery-doc-and-protos-are-stale`** (UIM-51) · Verified · probe
The public discovery document and the installed `google-cloud-dialogflow`
protos SHALL both lag the surface in active use — no `companionAgents`
resource, no `isReactiveQuery`, no `generateCompanionSuggestionsResponse`.
REST plus live probing is the only accurate reading.
*Evidence:* `docs/reference/qa-log.md` UIM-51.

**`companion-agents-supports-list-and-delete`** (UIM-16, UIM-52) · Verified · probe
The `companionAgents` resource SHALL support `LIST` and `DELETE`, neither
documented in the `aa-engineering` reference; `DELETE` SHALL
require the referencing conversation profile be deleted first.
*Evidence:* `docs/reference/qa-log.md` UIM-16, UIM-52.

**`proactive-reactive-enabled-flags-are-undocumented-but-real`** (UIM-18) · Verified · probe
`proactiveEnabled` / `reactiveEnabled` on tool specs SHALL be undocumented
but real, surviving a live GET round-trip.
*Evidence:* `docs/reference/qa-log.md` UIM-18.

**`region-must-match-the-consumer`** (UIM-19) · Verified · probe
The Companion Agent SHALL live only in the region also hosting its
consumer (`us`, not `global`); `global` SHALL host unrelated legacy
conversation profiles.
*Evidence:* `docs/reference/qa-log.md` UIM-19.

**`companion-inert-until-attached-to-a-profile`** (UIM-20) · Verified · probe
A companion agent SHALL be inert until attached to a conversation profile's
`humanAgentSuggestionConfig.companionAgent`.
*Evidence:* `docs/reference/qa-log.md` UIM-20.

**`push-without-overwrite-never-deletes`** (UIM-59) · Verified · probe
`cxas push` without `--overwrite` SHALL never delete a resource absent from
the import, and SHALL report success regardless.
*Evidence:* removing three python tools from the twin app and pushing
reported success; `cxas tools list` and `verify.py` still showed them live.
`cxas push --overwrite` removed them.

## I · Reactive-only copilot

Settled by the spike in `docs/research/reactive-copilot-spike.md`; scripts named per
requirement live in `docs/research/reactive-companion/` — this is the one cluster with
real harness-class evidence throughout.

**REQ-I1** · Verified · harness
WHERE a conversation profile carries a `notificationConfig` topic, the
Companion Agent SHALL publish each reactive answer to that topic under the
`answerRecord` its `analyzeContent` response returned inline.

**REQ-I2** · Verified · harness
IF a conversation profile has no `notificationConfig`, THEN every reactive
answer SHALL be lost with no error on any channel.
*Impact:* the single silent misconfiguration that makes a copilot look
broken.

**REQ-I3** · Verified · harness
A conversation carrying only a `HUMAN_AGENT` participant SHALL accept
reactive queries.

**REQ-I4** · Verified · harness
WHILE a conversation is in progress, the Companion Agent SHALL answer
successive reactive queries with the thread's earlier turns in context.
*Evidence:* a fact from turn 1 recalled verbatim at turns 2, 5, 8, 9 in two
nine-turn threads.

**REQ-I5** · Verified · harness
IF the Companion Agent answers a turn by refusing to retain what it was
told, THEN it SHALL deny holding that fact for the remainder of the thread,
irrecoverably.
*Evidence:* 19 threads; every recall miss followed such a refusal; the
imperative "Remember this:" triggered the refusal 6/6.

**REQ-I6** · Verified · harness
The Companion Agent SHALL retain transcript facts, not chat-turn facts.
*Evidence:* an `END_USER` transcript message recalled 3/3 in the same
threads where a chat-turn fact was refused and lost.

**`reactive-thread-is-unreadable-server-state`** (UIM-39) · Verified · probe
The reactive thread SHALL be server-side state the caller cannot read back:
context carries across turns in one conversation while `messages.list` on
that conversation SHALL return 0 messages.
*Evidence:* `docs/reference/qa-log.md` UIM-39 — a host must keep its own copy of the
thread to render it; it cannot be rebuilt from Google after a reload.

**REQ-I7** · Verified · harness
IF context is supplied through `conversations:ingestContextReferences`,
THEN it SHALL be stored and SHALL NOT reach the reactive agent.
*Suspect:* the `companion_agent_context_reference` project flag.

**REQ-I8** · Verified · harness
IF knowledge is configured as `guidanceSkillConfig.dataStoreAgent`, THEN
reactive answers SHALL NOT use it, and the answer text MAY contain a raw
`<tool_code>` block naming tools that do not exist.
*Consequence:* reactive knowledge requires a CES search tool marked
`reactiveEnabled`, not the companion's knowledge field.

**REQ-I9** · Verified · harness
WHEN a reactive query implies a tool marked `reactiveEnabled`, the Companion
Agent SHALL execute it and attach `toolCall`/`toolCallResult` to the answer.

**REQ-I10** (also see `confirm-suggestion-input-executes-pending-tool`
above) · Verified · harness
WHEN a reactive turn proposes a tool whose `confirmationRequirement` is
`REQUIRED`, the answer SHALL carry `state: NEEDS_CONFIRMATION`, and a
subsequent CONFIRM `analyzeContent` SHALL execute it.
*Evidence:* `order_new_card` proposed reactively, confirmed with `200 {}`,
result published to the topic.

**REQ-I11** · Verified · harness
IF a tool returns an error, THEN the answer MAY assert a fabricated
explanation for it.
*Evidence:* an `INVALID_REQUEST` result produced a fabricated formatting
rule; separately, a turn following a `NEEDS_CONFIRMATION` proposal claimed
the order had been placed with no tool call attached.
*Consequence:* answer text must never be rendered without reconciling it
against `toolCalls` (see `REQ-I11b-f` in `frontend-requirements.md`).

**REQ-I12** · Verified · harness
IF a conversation is completed, THEN reactive queries against it SHALL
return `400 FAILED_PRECONDITION`.
*Consequence:* one conversation is one chat thread; completing it destroys
that thread (rationale for `REQ-I12b-r`, `gateway-requirements.md`).

**REQ-I13** · Verified · harness
A reactive answer SHALL be published within 8 seconds of the query (observed
1.7–7.2 s over five queries), trailing the `analyzeContent` response by
roughly 50 milliseconds.
*Note:* an earlier figure of 22–29s was an artifact of this repo's own
polling loop (UIM-43), not the platform — measure from `message.publishTime`.

---

## Known but untested

- **REQ-B3** — the "Card status and suspension" guidance title has no dated
  live-run transcript beyond the "Conversations that work today" table
  entry; the next live run should capture one.
- **REQ-A6**, **REQ-F2**, `tool-identity-is-asymmetric-by-source` (UIM-11),
  `ces-tool-specs-only-resolves-short-tool-ids` (UIM-12),
  `context-session-id-is-a-constant-without-a-flag` (UIM-13) — all `docs`
  class: sourced from the Optum pilot's own documentation or an external
  tool (`companion-cli`), never reproduced against this repo's own live
  infrastructure. A harness step against `losoya-demo-1` would close all
  five at once (same profile family, same PATCH/create surface).
- **Per-message and per-turn size ceilings on `SuggestionInput`/`toolResponse`**
  — nothing in `docs/reference/qa-log.md` or `docs/requirements/register-history.md` measures a
  provider-side size limit on a confirm's `parameters` map or a tool result;
  the only bound this repo has (65 536 bytes) is the gateway's own choice, not
  a provider fact (see `gateway-requirements.md`).
- **Push message ordering** — whether Pub/Sub push preserves order across
  several guidance messages published for one turn is assumed, not measured
  anywhere in this repo.
- **Voice/audio modality on the Companion Agent API** — every row above is
  the text (paired-portal) path; nothing here says anything about voice.

## Adding a row

State the Google behaviour in one sentence, the evidence class it earned
(harness/probe/library-types/docs/unmeasured), and the proof — a script
name, a live date and what ran, a `docs/reference/google-ui-modules/` file, or a doc citation. If
the row splits a requirement with a gateway or frontend obligation, name the
split sibling in both directions. Never raise Status past what the evidence
proves; a docs-only row stays docs until this repo reproduces it live.
