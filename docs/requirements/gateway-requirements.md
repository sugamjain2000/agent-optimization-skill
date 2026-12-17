# Gateway requirements

What the Python gateway does about the provider contract, and what it promises
on its own — the seams `docs/requirements/register-history.md` called `backend/src/console/*`
and `backend/tests/*`. That code has since moved; every path below is cited
in its **new** location: `middleware/gateway/src/companion_gateway/...` and
`middleware/gateway/tests/...`. If a cited path does not yet exist at that
location, the move is still in flight — check `middleware/gateway/src/companion_gateway/`
for the equivalent module before assuming the row is stale.

This is a split of `docs/requirements/register-history.md`. Original REQ ids are kept. A row
whose text mixed a Google fact with a gateway obligation was split at the
source; the contract half lives in `provider-contract.md` under the bare
`REQ-xx`, and the gateway half is `REQ-xx-r` here, with **Relies on** naming
the contract row it rests on. A row with no Google-fact half keeps its bare
id (`REQ-H1`, `REQ-I12b`, …) — it was never split, it is simply gateway-owned
end to end.

**Status** vocabulary is `docs/requirements/register-history.md`'s own, unchanged: **Verified**
(reproduced live), **Corrected**, **Built** (code/tests green, not yet
exercised live), **Not built**, **Blocked**. No row's status is raised past
what its own evidence supports.

The [requirements index](README.md) identifies each register’s owner. Current
status and evidence remain in the individual rows below.

**How to trace a failure**: start from the symptom in the widget, find the
`frontend-requirements.md` row that names it, follow its `Contract` column
here, and check this row's own evidence — a named `middleware/gateway/tests/...`
test, or a live run's timestamp. If the test is green but the live behaviour
is wrong, follow **Relies on** to `provider-contract.md` and check whether
the platform's own behaviour has drifted since that row's evidence date. If
there is no test at all (`(no test)` below), the gap is real — it is also
listed in *Known but untested*.

---

## A · Suggestion delivery

**REQ-A5-r** (gateway half of `REQ-A5`, contract: `provider-contract.md`
`REQ-A5`) · Verified
The portal SHALL accept suggestion arrays under both `suggestionResults`
(push) and `humanAgentSuggestionResults` (inline).
*Evidence:* positive coverage of `humanAgentSuggestionResults`:
`middleware/gateway/tests/test_media_bidi_ingress.py:158,299`,
`middleware/gateway/tests/test_runtime.py:32,121`; positive coverage of
`suggestionResults` (push) runs throughout
`middleware/gateway/tests/test_provider_events_normalizer.py`; both keys'
malformed/wrong-type path is parametrised over
`["suggestionResults", "humanAgentSuggestionResults"]` in
`middleware/gateway/tests/test_provider_events_normalizer.py:723`.
*Relies on:* `provider-contract.md` `REQ-A5`.

## B · Conversation behaviour

**REQ-B6-r** (gateway clause of `REQ-B6`; frontend clauses in
`frontend-requirements.md` `REQ-B6-f`) · Built 2026-09-05
The gateway SHALL emit exactly one `proactive_guidance` per guidance and never
an empty guidance list.
*Evidence:* (no test.)
*Rationale:* `provider-contract.md` `REQ-B5` — silence is normal, not
failure; clearing on an empty turn would make cards vanish mid-call.
*Relies on:* `provider-contract.md` `REQ-B5`.

## C · Tool execution

**REQ-C3** · Verified
The gateway SHALL serve the companion's tool operations at
`/api/v1/companion-tools/*`, authenticated by OIDC from the CES service
agent, so tool calls resolve against conversations it owns.
*Evidence (live 2026-09-05):* `POST /api/v1/companion-tools/member-context
200` from Google egress over the `gecx-aa.losoapps.com` tunnel, carrying a
CES service-agent ID token whose `aud` is the operation URL; the guidance
card then quoted the synthetic record. 970 backend tests.
*Relies on:* `provider-contract.md` `sandbox-tool-calls-carry-no-auth-header`
(UIM-57 — why the python-sandbox transport can never satisfy this route's
auth gate) and `toolset-oidc-audience-is-the-operation-url` (UIM-58 — why
the audience check is per-route, not per-server).

**REQ-C5-r** (gateway clause of `REQ-C5`; contract:
`provider-contract.md` `REQ-C5`; client/host clauses in
`frontend-requirements.md` `REQ-C5-f`) · Built 2026-09-05
The gateway SHALL identify a tool execution by provider `answerRecord`,
collapsing attachments across cards, newest state wins.
*Evidence:* `middleware/gateway/tests/test_provider_events_normalizer.py:233,289`.
*Relies on:* `provider-contract.md` `REQ-C5`
(`same-tool-call-attached-to-several-cards`).

**REQ-C6a** · Verified
WHEN the agent confirms a `NEEDS_CONFIRMATION` tool card, the gateway SHALL
execute the pending call.
*Built 2026-09-05:* `POST /api/v1/kit/gate` resolves the browser-side
`tool_call_id` to the provider `answerRecord` the gateway kept server-side and
posts `suggestionInput {CONFIRM, answerRecord, parameters}` on the
HUMAN_AGENT participant.
*Live 2026-09-05:* three gaps stood between "Built" and a working button,
all found by clicking it (UIM-71): the normalizer never emitted
`gate.pending`; the paired host never wired the card's decision (see
`frontend-requirements.md`); the CONFIRM body sent an empty `parameters` map,
which the provider rejects — the gateway now echoes the tool call's own
`inputParameters`, kept server-side and forwarded. With those in place:
Approve → `POST /api/v1/kit/gate 200` → provider CONFIRM → CES called the
tool through the tunnel, `200`.
*Relies on:* `provider-contract.md` `confirm-suggestion-input-executes-pending-tool`
(UIM-45), `REQ-C4`.

**REQ-C6b** · Verified
WHEN the gateway's own tool route serves a call that has a `RUNNING` gate
placeholder for that tool action, the gateway SHALL append `tool.execution
COMPLETED` under the same `execution_id`.
*Why:* after a proactive-path CONFIRM the provider executes the tool but
publishes no `COMPLETED` tool call afterward (`provider-contract.md`
`proactive-confirm-publishes-no-completed-tool-call`, UIM-72) — without this
the row stays `RUNNING` and the card stays `confirmed`.
*Built 2026-09-05:* `begin_gate` indexes the placeholder by `(call, tool
action)`; `order_new_card` and `find_duplicate_cases` complete it with a
text-only preview
(`middleware/gateway/src/companion_gateway/kit/gate_completion.py`,
`middleware/gateway/tests/test_kit_gate_completion.py`,
`middleware/gateway/tests/test_companion_tools_service.py::test_order_new_card_completes_a_pending_gate_for_this_call`).
*Live 2026-09-05:* Approve → gate `200` → CES called `order-new-card` →
`tool.execution` `RUNNING` (seq 7) then `COMPLETED` with the preview (seq 8)
under one `execution_id`; the gate card cleared itself.
*Relies on:* `provider-contract.md` `proactive-confirm-publishes-no-completed-tool-call`.

**REQ-C6c** · Verified
`REJECT` SHALL fail loud with `501 GATE_REJECT_UNSUPPORTED` until a provider
action is proven.
*Evidence:* `middleware/gateway/src/companion_gateway/kit/service.py:533-534`
returns `501, "GATE_REJECT_UNSUPPORTED"`;
`middleware/gateway/tests/test_kit_contract.py:616 test_gate_reject_returns_typed_501_regardless_of_tool_call`.

**REQ-C7-r** (gateway clause of `REQ-C7`; host clause in
`frontend-requirements.md` `REQ-C7-f`) · Built
Tool history SHALL be derived from `tool.execution`, deduplicated by
`executionId` with the latest state winning.
*Evidence:* covered by the `REQ-C5-r` evidence above.
*Relies on:* `provider-contract.md` `module-keeps-its-own-unbounded-tool-history`
(UIM-66), `module-tool-history-mislabels-errors-as-success` (UIM-55 — a
rendering choice the gateway cannot correct from outside the module).

## D · Widget rendering (gateway-side)

**REQ-D4-r** (gateway clause of `REQ-D4`; client clause in
`frontend-requirements.md` `REQ-D4-f`) · Corrected 2026-09-05
The gateway SHALL project `toolDisplayDetails` → `tool_description` and
`inputParameters` → `parameter_summary` (keys kept, string values masked,
numbers/booleans as text) on every `tool_execution`; no raw provider payload
SHALL reach the browser.
*Decision:* measured, not assumed — the client's adapter was lossy for two
fields the module renders. Tool argument *values* still never reach the
browser (event-contract G2): string values are masked and only the key
survives. Showing real values needs a per-tool displayable allowlist that
nothing owns yet.
*Evidence:* `middleware/gateway/tests/test_provider_events_normalizer.py:254`
(masked `parameter_summary`, no raw).

**REQ-D6-r** (gateway clause of `REQ-D6`; contract:
`provider-contract.md` `REQ-D6`) · Verified (live 2026-09-05)
The gateway's normalizer SHALL render every proactive envelope the live feed
carries that the Google module renders, and SHALL NOT report known delivery
metadata or lifecycle events as unsupported content.
*Evidence:* ten "Unsupported content (proactive)" notices on one call before
the fix (UIM-64); fixed in
`middleware/gateway/src/companion_gateway/provider_events/normalizer.py`:
metadata allowed, known `ConversationEvent` types silent, per-result
generator answers routed through the summary normalizer.
`test_live_delivery_metadata_and_lifecycle_events_are_not_unsupported`,
`test_per_result_generator_summary_is_rendered`,
`test_unsupported_fall_through_logs_key_names_and_never_values`. Re-run
live: zero notices, zero fall-throughs on a 2-turn call.
*Relies on:* `provider-contract.md` `REQ-D6`.

**REQ-D7** · Built
WHEN normalized content is truncated to its bound, the gateway SHALL emit a
`companion_status` with `state: truncated`; WHEN a delivery shape is
unknown, the gateway SHALL emit `state: unsupported` and log key names only,
never values.
*Evidence:* `middleware/gateway/tests/test_provider_events_normalizer.py:953
test_malformed_collections_and_oversized_content_do_not_crash_or_escape_bounds`
(truncated), `:604 test_unsupported_fall_through_logs_key_names_and_never_values`,
`:511 test_unknown_nonempty_semantic_result_emits_bounded_status_without_echo`.
`docs/reference/event-contract.md` §Normalization guarantees.

**REQ-D8** · Built
Tool arguments, results, `answerRecord`s, and provider resource names SHALL
never reach the browser; display text with an embedded resource name SHALL
be reduced to its tail.
*Evidence:* `middleware/gateway/tests/test_provider_events_normalizer.py:181
test_tool_results_arguments_and_provider_resources_are_never_projected`,
`:318 test_correlation_carries_the_raw_answer_record_for_the_kit_gate_and_never_the_wire`,
`:342 test_resource_names_embedded_in_display_text_are_redacted_or_reduced_to_tails`.

## E · Workflow

**REQ-E1-r** (gateway clause of `REQ-E1`; contract:
`provider-contract.md` `REQ-E1`) · Corrected
The gateway SHALL never read `workflowState` from a provider payload; every
`workflow.update` event SHALL originate from `companion_tools.service`.
*Evidence:* absent from every inline response and every push message; the
normalizer never sets it from provider data.
`middleware/gateway/tests/test_companion_tools_service.py:292` exists in
spirit but is not yet a normalizer-side negative assertion that a
provider-supplied `workflowState` is discarded.
*Relies on:* `provider-contract.md` `REQ-E1`
(`workflow-state-is-not-a-google-wire-field`, UIM-14).

**REQ-E2-r** (gateway clause of `REQ-E2`; contract:
`provider-contract.md` `REQ-E2`; client/host clauses in
`frontend-requirements.md` `REQ-E2-f`) · Verified (live 2026-09-05)
WHEN the Companion Agent calls a workflow operation, the gateway SHALL
compose `WorkflowStatePayload` from `sop_definitions.json` on each workflow
route and append `workflow.update` with `visible_to: ["agent"]`, idempotent
per step.
*Evidence:* `middleware/gateway/tests/test_companion_tools_service.py:292,370`.
`CompanionToolService.start_workflow` / `advance_workflow` /
`complete_workflow` / `capture_step` compose the snapshot from
`middleware/gateway/src/companion_gateway/companion_tools/sop_definitions.json`
and append it through the same `CommittedEventPublisher` every other assist
surface uses. A started workflow's snapshot lands on the call's event log
with `visible_to: ["agent"]`; a blocked advance emits nothing; a retried
advance for the same step is idempotent; the walkthrough to completion marks
every step DONE. Simplified versus the pilot: presence-only step validation,
and `complete_workflow` takes the model's stated `last_completed_step_ref`
at face value.
*Live 2026-09-05:* `start-workflow`, `advance-workflow` and `capture-step`
all `200` on one call; first attempt 422'd on a toolset-schema mismatch
(`provider-contract.md` `REQ-E2`).
*Depends on:* `REQ-C3`. *Relies on:* `provider-contract.md` `REQ-E2`.

**REQ-E3-r** (gateway clause of `REQ-E3`; client/host clause in
`frontend-requirements.md` `REQ-E3-f`) · Built
WHEN an Agent seat posts `POST /api/v1/kit/workflow-capture` for the live
call it holds, the gateway SHALL resolve the SOP by the wire `workflowRef`
(`WorkflowStatePayload.workflow_id`), apply the optional `key`/`value`
through the same `CompanionToolService` advance the companion's own
`advance-workflow` tool uses, append the resulting `workflow.update` with
`visible_to: ["agent"]`, publish it to the live stream, and answer the
camelCase `KitWorkflowCaptureResult`. An unresolvable SOP or step SHALL be
`404` and emit nothing; a seat that is not the Agent's SHALL be `403`; a
call that is not live SHALL be `409`; a deployment with no workflow surface
composed SHALL be `501` rather than a silent no-op.
*Evidence:* `middleware/gateway/tests/test_kit_workflow_capture.py` — 13 tests:
`test_capture_with_key_and_value_advances_and_emits`,
`test_capture_missing_required_value_is_blocked_and_emits_nothing`,
`test_capture_finishing_the_last_step_completes_the_sop`,
`test_capture_unknown_workflow_id_is_404_and_emits_nothing`,
`test_capture_unknown_step_is_404_and_emits_nothing`,
`test_capture_key_without_value_is_422`,
`test_capture_for_another_conversation_is_404`,
`test_capture_from_a_caller_seat_is_403_and_emits_nothing`,
`test_capture_without_controller_identity_is_422`,
`test_capture_without_a_session_is_401`,
`test_capture_on_a_completed_call_is_409`,
`test_capture_route_exists_but_refuses_when_no_workflow_surface_is_composed`,
`test_repeated_capture_of_the_same_step_is_idempotent`.
The route is `build_kit_router`'s `workflow_capture`
(`middleware/gateway/src/companion_gateway/kit/routes.py`), the orchestration
is `KitOperationService.workflow_capture`
(`.../kit/service.py`), and the advance itself is
`CompanionToolService.capture_workflow_step_for_conversation` →
`advance_workflow_for_call` (`.../companion_tools/service.py`), the exact
body `advance_workflow` runs for the model. Ported from
`aa-companion-voice-pilot`'s `backend/conversation_events/kit_routes.py`
(`capture_workflow_step`), whose ack stays snake_case; this one is
camelCase like the rest of the Kit contract, and the Kit client normalizes
both. No live run yet.
*Depends on:* `REQ-E2-r`, `REQ-C3`.

## G · Portal (server rows)

**REQ-G1** · Verified
Two browsers SHALL claim a caller seat and an agent seat in one room and
exchange messages through the backend.
*Note:* seats are cookie and lease based; there is no user authentication —
the authority model is Group J.

**REQ-G2** · Verified
The agent seat SHALL receive assist state over SSE while the caller seat
polls.
*Note:* suggestions are agent-only, filtered server-side (`REQ-J4-r`).

**REQ-G4-r** (gateway clause of `REQ-G4`; host/client clauses in
`frontend-requirements.md` `REQ-G4-f`) · Verified (live 2026-09-05)
The gateway SHALL hold the inline `answerRecord` and resolve the pushed answer
to it, emitting `companion_message` then `operation_update completed`.
*Evidence:* `middleware/gateway/tests/test_provider_events_application.py:280,293-294`.
*Live:* a question typed into the module's own composer produced exactly
one `POST /api/v1/kit/inquiry 202` and a grounded answer rendered under the
same question bubble.

**REQ-G5** · Verified (live 2026-09-05)
WHILE the Agent seat is reserved by a live offer or holding an active call,
the gateway SHALL treat the seat's presence heartbeat as a lease renewal, not
a conflict.
*Evidence:* the heartbeat's `409 AGENT_UNAVAILABLE` during `reserved`
dropped the seat and let the offer expire unaccepted (UIM-60, our own bug —
not a Google behaviour); after the fix a heartbeat during a live offer
returned `200` and the offer stayed acceptable.
`middleware/gateway/tests/test_call_lifecycle.py::test_heartbeat_during_a_live_offer_renews_the_reservation_instead_of_conflicting`.

**REQ-G7-r** (gateway clause of `REQ-G7`, misplaced under Group B in
`docs/requirements/register-history.md` — filed here under its actual group; host clause in
`frontend-requirements.md` `REQ-G7-f`) · Verified
WHEN an offer expires unaccepted, the gateway SHALL restore `available` on
offer expiry/decline while the lease is live, else `offline`; the heartbeat
during `reserved` SHALL renew, not `409` (folds in `REQ-G5`).
*Evidence:* `middleware/gateway/tests/test_call_lifecycle.py:497,533,272`.
*Evidence:* UIM-63 (our own bug, not a Google behaviour).

**REQ-G8** · Verified (live 2026-09-05)
WHILE a call is accepted, the gateway SHALL enforce a call duration cap
(`max_call_seconds`, default 1800 s) and close admission with
`CALL_DURATION_EXCEEDED` once the deadline passes.
*Evidence:* `middleware/gateway/src/companion_gateway/calls/service.py:611-832`;
`middleware/gateway/tests/test_call_terminal_lifecycle.py:294-299,312-317,353-358`;
deadline monitor mechanics in
`middleware/gateway/tests/test_call_deadline_monitor.py`.
*Live:* two demo calls ran to the deadline and both seats returned to the
lobby on their own (frontend behaviour, not independently tested — see
*Known but untested*).

**REQ-G8b** · Not built
**WHEN** a call is within five minutes of its cap, the gateway SHALL emit a
`conversation.state` deadline notice both seats can render; **WHEN** the
agent extends, the gateway SHALL move the deadline by `extend_call_seconds`
(default 900 s) at most `max_extensions` (default 2) times; **WHEN** the cap
finally passes, the gateway SHALL end the call as a normal completion (summary
still available), not as `CALL_DURATION_EXCEEDED`.
*Decision 2026-09-06 (Bobby, grill-me):* the cap is our own runaway guard —
Dialogflow imposes none — so warn and let the agent extend; the failure
state is reserved for genuine faults.
*Depends on:* `REQ-G8`; frontend half `frontend-requirements.md` `REQ-G8b-f`.

**REQ-G9** · Built
IF the provider fails a message send, THEN the gateway SHALL surface a typed
failure (`PROVIDER_UNAVAILABLE`, `PROVIDER_RATE_LIMITED`, and the rest of a
named allowlist) with message state `failed`, and an unrecognised provider
failure identity SHALL be redacted before it reaches the response or
storage.
*Evidence:* `middleware/gateway/src/companion_gateway/calls/messages.py:55-65`;
`middleware/gateway/tests/test_paired_messages.py:870
test_known_provider_failure_is_stable_typed_failure_not_optimistic_success`,
`:902 test_unknown_provider_failure_identity_is_redacted_from_response_and_storage`.

**REQ-G9b** · Not built
**WHEN** the provider is slow or unavailable during a call, the gateway SHALL
commit the caller's turn to the transcript as delivered (the human
conversation never depends on Agent Assist), SHALL emit an agent-only
`companion_status` (`state=unavailable` while guidance is late, `failed`
with a retry hint on a real provider failure), and SHALL NOT surface a
failed message state to the caller.
*Decision 2026-09-06 (Bobby, grill-me):* agent-only notice, caller
unaffected — the demo story is never broken from the customer's side.
*Depends on:* `REQ-G9`; frontend half `frontend-requirements.md` `REQ-G9b-f`.

**REQ-V1** · Not built
The gateway SHALL carry paired voice calls (BiDi per participant, media
readiness, cleanup) as the pilot did, behind `features.voice`.
*Decision 2026-09-06 (Bobby, grill-me):* voice is in scope. Start with a
source comparison of `middleware/gateway/src/companion_gateway/media/`
against the pilot's audio path (the pilot repository in its own checkout;
it is no longer vendored here), then write the voice group for
all three registers before building.
*Evidence:* `media/` exists with the pilot's tests (`test_media_*.py`), unverified here; `readyz` reports
`voice: false`.

**REQ-G11** · Built (live 2026-09-05)
WHEN the agent submits a question through the native panel's own composer,
the gateway SHALL accept it at `/api/v1/kit/inquiry` and drive the
`operator_inquiry` / `operation_update` lifecycle to completion.
*Evidence:* `middleware/gateway/tests/test_kit_contract.py:308
test_inquiry_commits_agent_events_before_reactive_provider_and_exact_correlation`;
`middleware/gateway/tests/test_provider_events_application.py:280`. `REQ-G4-r`
covers only the module's own composer; this row is the native panel's.
*Live:* the composer submits on its send button; the pane's synthetic Enter
did not submit (a tooling artefact, not verified against a human keyboard —
frontend rendering not independently tested, see *Known but untested*).

**REQ-G12** · Verified (live 2026-09-05)
WHEN the agent asks for a summary from the native panel, the gateway SHALL
accept it at `/api/v1/kit/summary`, drive the `operation_update` lifecycle,
and deliver the provider's summary as a `summary` surface with sections.
*Evidence:* `middleware/gateway/tests/test_kit_summary_feedback.py` (30 tests).
*Live:* `operation.update submitted` → `companion.surface.upsert summary`
with `sections` → `operation.update completed`; the Summary tab rendered
SITUATION / ACTION / RESOLUTION / CUSTOMER SATISFACTION / ENTITIES (frontend
rendering not independently tested, see *Known but untested*).

**REQ-G13** · Built
WHEN the agent rates a suggestion, the gateway SHALL accept
`/api/v1/kit/feedback` with one of `HELPFUL`, `UNHELPFUL`,
`CLICKED_AND_COPIED`, or `DISMISSED`, restrict it to the agent seat, and
treat an exact retry or a same-cursor restatement as a no-op.
*Evidence:* `middleware/gateway/tests/test_kit_summary_feedback.py:709
test_all_public_feedback_ratings_persist_without_coercion`, `:786
test_feedback_exact_retry_and_restatement_are_200_semantics`, `:853
test_feedback_denies_unknown_suggestion_and_non_agent_without_mutation`,
`:964 test_summary_and_feedback_are_agent_only_but_available_post_call`.
*Correction:* edited feedback text is explicitly not supported — `:768
test_feedback_edited_text_is_explicitly_unsupported_without_mutation`.

**REQ-G14** · Built
WHERE an offer's lifetime is configured, the gateway SHALL default
`offer_lifetime_seconds` to 60 seconds and bound it between 5 and 120 under
`[limits]`.
*Evidence:* `middleware/gateway/src/companion_gateway/config.py:84` —
`offer_lifetime_seconds: int = Field(default=60, ge=5, le=120)`. No unit
test names this field directly. *Live:* `REQ-G5` ran with a local override
of 90s; neither observation exercises the 60s default or the 5-120 bounds.

## H · Environment and endpoints

**REQ-H1** · Verified (built and verified 2026-09-05)
The portal's externally reachable base URL SHALL be supplied by named
environment configuration, and SHALL never be embedded in a committed
resource definition.
*Evidence:* `demo-build/demo-example/03-build/live-companion/configure/tools-app/environments/<name>.json`
(local, gitignored; placeholder examples committed) carries the CES app,
server URL and pull subscriptions; `push.py --env dev` rendered
`environment.json`, pushed with `--overwrite`, and `verify.py` passed
against the live twin app.

**REQ-H2** · Built
IF a CES app push or a push-subscription creation is attempted with a
loopback or private-network URL, THEN the tooling SHALL refuse and name the
offending value.
*Evidence:* `push.py` refuses loopback, private, non-https and
reserved-domain URLs and an `--app` that does not match the environment;
`middleware/gateway/src/companion_gateway/runtime/network_guard.py` makes a
non-memory (deployed) profile refuse to boot on such a companion-tools
audience, naming the value. Tests on both; the boot refusal has not been
exercised on a real container yet.

**REQ-H3** · Built
The environment file SHALL name the app and subscription, and `push.py`
SHALL refuse a mismatched `--app`.
*Evidence:* `demo-build/demo-example/03-build/live-companion/configure/tools-app/tests/test_push.py:107
test_require_app_matches_accepts_the_exact_app`, `:111
test_require_app_matches_refuses_a_mismatched_app`, `:143
test_run_push_refuses_app_mismatch_before_any_subprocess_or_render`. No
second environment exists yet, so "each environment owns its own app" is
not itself proven.

**REQ-H4** · Built
The portal SHALL ingest suggestions from Pub/Sub pull subscriptions, so no
environment needs a public endpoint or tunnel for guidance.
*Evidence:* `ProviderPullIngress`
(`middleware/gateway/src/companion_gateway/provider_events/pull.py`) hands a
decoded pull message to `ProviderEventApplication.ingest`; 17 `def test_` functions in
`middleware/gateway/tests/test_provider_pull.py` (21 collected pytest items)
cover decode/hand-off, ack-only-on-success, no-ack-on-failure, HTTP backoff,
clean cancellation, and the config fail-loud paths. 913 backend tests pass.

**REQ-H5** · Built
WHILE the dev tunnel is up, the ingress SHALL expose only
`^/api/v1/companion-tools/*`; nothing else on the backend SHALL be reachable
from outside.
*Evidence:* `docs/specs/live-portal-spec.md:288`;
`demo-build/demo-example/03-build/live-companion/configure/tools-app/README.md:40`. *Live 2026-09-05*
(`docs/specs/live-portal-spec.md`, not `docs/reference/qa-log.md`): a scoped path returned
FastAPI's own JSON 404 while `/api/readyz` returned the tunnel's own
catch-all 404 from the public internet. Kept at Built rather than Verified
because this check is not recorded in `docs/reference/qa-log.md`.

**REQ-H6** · Built
IF `[companion_tools]` is half-filled, a pull subscription names a
subscription from another project, or Firestore storage is selected with no
project, THEN the gateway SHALL refuse to boot and name the offending field.
*Evidence:* `middleware/gateway/tests/test_companion_tools_runtime_composition.py:74
test_half_supplied_credentials_fail_loud`, `:61
test_enabling_without_credentials_fails_loud`, `:66
test_enabling_without_the_paired_runtime_fails_loud`, `:82
test_invalid_service_account_email_fails_loud`;
`middleware/gateway/tests/test_provider_pull.py:140
test_pull_subscription_from_a_foreign_project_is_refused`;
`middleware/gateway/tests/test_config.py:82
test_storage_mode_is_the_only_switch_and_requires_coherent_fields`. *Note:*
constructor/validation-time refusals, not yet exercised against a booting
deployed container.

## I · Reactive-only copilot (gateway rows)

**REQ-I12b** · Built
The gateway SHALL NOT complete the provider conversation on session end or tab
close; completion happens only on an explicit End action.
*Evidence:* `middleware/gateway/src/companion_gateway/calls/routes.py:578-593`
routes `end`/`reset` only from an explicit POST; `runtime/controller.py`
likewise only completes the provider conversation from explicit `end`/`reset`
calls. *Built 2026-09-05:* pinned by
`middleware/gateway/tests/test_gateway_leave_does_not_complete_call.py` (seven
tests): agent or caller leaving mid-call is refused with `409 ACTIVE_CALL`;
controller release, presence-lease lapse and the disconnected grace never
complete the provider conversation; an explicit End completes it exactly
once.
*Relies on:* `provider-contract.md` `REQ-I12` (completing a conversation
destroys the thread — the rationale for never doing it implicitly).

**REQ-I15** · Not built
The portal SHALL carry durable context as conversation transcript messages
rather than as chat turns.
*Evidence:* no such seeding exists. *Decision 2026-09-05:* stays Not built,
deliberately — the demo has no durable context source to seed. Revisit when
a pre-call context exists (CRM screen-pop, IVR intent).
*Relies on:* `provider-contract.md` `REQ-I6` (transcript facts are retained,
chat-turn facts are not) and `REQ-I7` (`ingestContextReferences` is stored
but not consulted).

## J · Security and delivery

**REQ-J1** · Built
Every `/api/v1/{calls,kit,access}/*` mutation SHALL require the signed
browser cookie and the current controller (id, epoch); a stale epoch SHALL
return `409 STALE_CONTROLLER` with no lifecycle or provider side effect, and
role confusion or cookie tampering SHALL be refused without side effects or
leaking provider detail into the response.
*Evidence:* `middleware/gateway/tests/test_call_routes.py:458
test_role_confusion_and_stale_controller_cannot_mutate_lifecycle`, `:524
test_cookie_tampering_missing_authority_and_validation_are_redacted`;
`middleware/gateway/tests/test_access_sessions.py:391
test_controller_authority_expires_after_thirty_seconds`, `:411
test_abandoned_seat_cannot_be_renewed_after_disconnected_grace`;
`middleware/gateway/tests/test_presenter_authority.py:126
test_presenter_admission_is_deny_by_default_and_rechecked_after_issue`,
`:352 test_corrupt_persisted_session_and_controller_fail_closed`.

**REQ-J2** · Built
WHEN a scope exceeds its per-minute limit, the gateway SHALL return `429` with
`Retry-After`, sharing paired and presenter accounting per call and room,
and SHALL fail closed on a storage failure.
*Evidence:* `middleware/gateway/src/companion_gateway/config.py:81-92`
(sessions 12/min burst, lifecycle 12/min, messages 60/min, companion 12/min,
feedback 10/min); `middleware/gateway/tests/test_rate_limits.py:125
test_storage_failure_and_corrupt_or_future_documents_fail_closed`, `:192
test_paired_and_presenter_actions_share_call_and_room_accounting`.

**REQ-J3** · Verified
The controller lease SHALL run 30 s with a 15 s renew, allow single-tab
takeover, and grant a disconnected grace before the seat is released.
*Evidence:* `middleware/gateway/tests/test_access_sessions.py:171
test_controller_takeover_renew_release_and_stale_rejection`, `:411
test_abandoned_seat_cannot_be_renewed_after_disconnected_grace`. The
frontend half of this lease's live behaviour is `frontend-requirements.md`
`REQ-G6`.

**REQ-J4-r** (gateway clause of `REQ-J4`; host clause in
`frontend-requirements.md` `REQ-J4-f`) · Built
Agent-only events (`visible_to`) SHALL be filtered server-side per stream
and never serialised to a caller-visible stream.
*Evidence:* `middleware/gateway/tests/test_event_stream.py:167
test_role_filtering_advances_across_hidden_sequence_gap`.

**REQ-J5-r** (gateway clause of `REQ-J5`; client clause in
`frontend-requirements.md` `REQ-J5-f`) · Built
Delivery SHALL be at-least-once with `eventId` dedupe and a contiguous
`sequence`; a gap SHALL trigger re-replay from `afterSequence`; every
mutation SHALL carry an idempotency key that cannot be reused for another
intent.
*Evidence:* `docs/reference/event-contract.md` §Delivery;
`middleware/gateway/tests/test_access_sessions.py:132
test_idempotency_key_cannot_be_reused_for_another_intent`;
`middleware/gateway/tests/test_paired_messages.py:633
test_exact_retry_survives_cursor_advance_but_new_stale_mutation_is_fenced`.

---

## Live runtime compatibility

This requirement belongs to the full live runtime. Companion Replay references
it as a shared-code regression dependency and does not count it toward Replay
completion. Existing detailed live requirements above retain their own status.

**live-runtime-preserved** · Built · Owner: gateway

**WHILE** Demo Console runs in live mode, the full Companion runtime SHALL retain
its real provider sessions, text, voice, tool and existing paired/standalone
behavior.

*Evidence:* The [baseline build review](../../../gecx-executive-demo/.adlc/work/companion-replay/BUILD-REVIEW.md)
records 1,050 gateway tests and full CI at Console commit
`94a73bcdafdcfc681349f62c860f62ed19aec5aa`.
*Remaining acceptance:* Real protected microphone release acceptance remains
with the live runtime; hermetic media fixtures do not replace that proof. This row
preserves the obligation previously filed in the Replay table; it does not
claim the live runtime's release acceptance is complete.

## Known but untested

- **`middleware/gateway/src` path migration** — every path above is cited in
  its post-move form (`companion_gateway/...`); this register was written
  while the move was in flight (`middleware/gateway/src/companion_gateway/`
  already existed with the full module tree at write time). Re-run
  `grep -rl` for any path that 404s against the actual tree before trusting
  a row's `Where`.
- **REQ-B6-r**, **REQ-D4-r**'s masking discipline beyond the one tested
  field, **REQ-E1-r**'s negative assertion — all explicitly "(no test)" or
  "in spirit" in their own evidence; each is a real behaviour with no
  regression guard.
- **REQ-G1**, **REQ-G2**, **REQ-G14** — no dedicated unit test names the
  seat-claim handshake, the SSE/poll split, or the `offer_lifetime_seconds`
  default/bounds; all three are exercised only incidentally by other tests
  or by a live run with an overridden config.
- **REQ-H2**, **REQ-H5**, **REQ-H6** — each explicitly notes its boot-time
  refusal has not been exercised against a real deployed container, only at
  the constructor/validation level.
- **REQ-C6a**'s three UIM-71 gaps (`gate.pending` never emitted, the
  decision wiring, the empty `parameters` map) were all found live, by
  clicking — none had a pre-existing test that would have caught them before
  the demo did. The same class of gap could exist in `REQ-G4-r`'s reactive
  path or `REQ-E2-r`'s workflow routes without a live run to find it.

## Adding a row

State the gateway's own obligation in one EARS sentence, cite the file and
line under `middleware/gateway/src/companion_gateway/` and the test under
`middleware/gateway/tests/` that proves it (or say "(no test)"), and — only if
the row rests on a Google fact — name the `provider-contract.md` row under
**Relies on**. Never raise Status past what the evidence proves.
