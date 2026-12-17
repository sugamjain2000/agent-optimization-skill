# Findings

What a vendor service actually did, newest last. A person sorts this file when the project ends.

## 2026-09-03 · A failed tool card appears only for a NEEDS_CONFIRMATION tool with an error result

Service: Agent Assist UI Modules, `https://www.gstatic.com/agent-assist-ui-modules/v1/companion_agent.js` as served that day (bytes not recorded)
Seen: Fed through the real module, `TRIGGERED` mounted no card in any combination tried: with `toolCallResult.error`, with `toolCallResult.content`, and with no result at all. `NEEDS_CONFIRMATION` mounted in all three: awaiting confirmation with no result, a completed card with `.content`, and an error card with `.error` showing an Error label, the message and a Rerun button in place of Run. So the state drives whether a card mounts, and `toolCallResult` drives what it shows. The tool's display-name field is `toolDisplayName`.
See it again: load the Google modules with a failed tool, such as the failure step in `middleware/replay/tests/fixtures/capability-coverage` served with `companion-replay --pack`; then change that tool's state to `TRIGGERED` and load it again.

## 2026-09-07 · Google's companion module does not show the tool calls in a reactive answer

Service: Agent Assist UI Modules, `https://www.gstatic.com/agent-assist-ui-modules/v1/companion_agent.js`, SHA-256 `24091679c37162af09a5b5d23e00067b21a3d0345e9f06b861538a2a347eb9df`
Seen: On the ANALYZE_CONTENT path, a reactive answer showed its text and sources, but the module did not add the tool calls from `reactiveResponse.toolCalls` to its tool list. Replay shows them in a labeled host view instead.
See it again: serve a Replay pack whose reactive answer carries tool calls, such as `middleware/replay/tests/fixtures/capability-coverage`, with `companion-replay --pack`; select Google modules and step to that answer. The removed browser test is `git show e37c375^:frontend/acceptance/companion-replay-coverage.spec.ts`.

## 2026-09-07 · The companion module's Run button sends the CONFIRM event itself

Service: Agent Assist UI Modules, `https://www.gstatic.com/agent-assist-ui-modules/v1/companion_agent.js`, SHA-256 `24091679c37162af09a5b5d23e00067b21a3d0345e9f06b861538a2a347eb9df`
Seen: Clicking Run on a pending tool card emitted the CONFIRM event directly. The host needed no confirmation step of its own; it waits for that event.
See it again: `make replay BUILD_DIR=demo-build/demo-example/03-build`, open Card replacement with Google modules, step to the pending approval and click Run. The removed browser test is `git show e37c375^:frontend/acceptance/companion-replay-presentation.spec.ts`.

## 2026-09-07 · The companion module shows workflow and guidance one at a time

Service: Agent Assist UI Modules, `https://www.gstatic.com/agent-assist-ui-modules/v1/companion_agent.js`, SHA-256 `24091679c37162af09a5b5d23e00067b21a3d0345e9f06b861538a2a347eb9df`
Seen: Opening the workflow view replaced the guidance view, and returning to guidance replaced the workflow. Tool history entries showed their results only after each entry's disclosure button was opened.
See it again: `make replay BUILD_DIR=demo-build/demo-example/03-build`, open a demo with a workflow in Google modules, open the workflow, then Tool history, then return to the assistant view. The removed browser test is `git show e37c375^:frontend/acceptance/companion-replay-exec.spec.ts`.

## 2026-09-07 · Agent Assist sent a summary on its own after a confirmed tool completed

Service: Agent Assist Companion on the conversation profile used for UAT, delivered on the Pub/Sub suggestions feed
Seen: About three seconds after `order_new_card` completed through the console gate, a summary arrived with no request from the gateway or the agent. It carried `situation`, `action`, `resolution` and `customer_satisfaction`, and entities such as the member ID. Seen in UAT run 1; the `declined-card` recording from UAT run 4 carries the same shape.
See it again: run a live chat call with `make dev` and pull subscriptions set, approve a tool through the gate, and watch the Summary tab for a summary that nobody requested.

## 2026-09-14 · The companion module has no Cancel button for a question and no Reject button for a tool

Service: Agent Assist UI Modules, `https://www.gstatic.com/agent-assist-ui-modules/v1/companion_agent.js`, SHA-256 `24091679c37162af09a5b5d23e00067b21a3d0345e9f06b861538a2a347eb9df`
Seen: While a question waited for an answer, and while a tool waited for approval, the module's accessibility tree listed no Cancel or Reject control.
See it again: `make offline`, open the agent seat with Google modules, send the assistant a question and read the accessibility tree before it answers. The removed browser test is `git show e37c375^:frontend/acceptance/assist-view-fixtures.spec.ts`.

## 2026-09-15 · The v1 bundle URLs have served the same bytes since at least 2026-09-07

Service: Agent Assist UI Modules, `v1/common.js` and `v1/companion_agent.js` on `https://www.gstatic.com/agent-assist-ui-modules/`
Seen: `common.js` had SHA-256 `499987687ab0374a23e9d21852889c310ac78a26b9e409161db90757974be3d9` (392,425 bytes) and `companion_agent.js` had SHA-256 `24091679c37162af09a5b5d23e00067b21a3d0345e9f06b861538a2a347eb9df` (1,260,010 bytes) on 2026-09-07, 2026-09-14 and 2026-09-15. The URL carries no version beyond `v1/`, so these hashes are the only pin.
See it again: `curl -s https://www.gstatic.com/agent-assist-ui-modules/v1/companion_agent.js | shasum -a 256`, and the same for `common.js`.

## 2026-09-19 · The companion module initializes a conversation over REST before its room join matters

Service: Agent Assist UI Modules, `v1/companion_agent.js` (SHA-256 `24091679c37162af09a5b5d23e00067b21a3d0345e9f06b861538a2a347eb9df`), observed through the console's own proxy
Seen: On bind, the module issues REST bootstrap reads through the proxy — `GET conversations/<id>`, `GET .../participants`, `GET conversationProfiles/<id>`, `PATCH .../participants/agent?updateMask=agentDesktopSource` — and emits `join-conversation` on the notifier socket. A suggestion frame pushed to the room only renders after that bootstrap succeeds; pushes to a room with no joined client are dropped silently (relay logs "no joined room" at INFO). Tool-driven workflow commits emit nothing to the room at all: `start-workflow`/`advance-workflow` commit the durable run and return the ack while the mounted module shows zero workflow DOM. A nonce-less `suggestion` frame carrying `suggestedWorkflows`/`workflowState` renders the suggested card and resyncs the stepper to the committed step.
See it again: `uv run verify/live_uim_workflow.py` — output lands in `verify/results/live_uim_workflow/`; the run prints the bound-room join flag, the zero-node reads after each tool verb, and the resync after the state push.

## 2026-09-18 · Tool history reads toolCallInfo.toolCall.toolDisplayName and renders "Unnamed Tool" otherwise

Service: Agent Assist UI Modules, `v1/companion_agent.js` (SHA-256 `24091679c37162af09a5b5d23e00067b21a3d0345e9f06b861538a2a347eb9df`)
Seen: Inside `v1/companion_agent.js`, helper `tU()` renders the label on both the Tool History tab and pending HITL confirmation cards via `let q = e.toolCallInfo?.toolCall, j = q?.toolDisplayName ?? "Unnamed Tool"`. Setting `toolDisplayName` only on the outer wrapper (`e.toolDisplayName`) leaves `q.toolDisplayName` undefined and renders `"Unnamed Tool"`. Setting `e.toolCallInfo.toolCall.toolDisplayName` renders the actual tool label everywhere.
See it again: Inspect `tU()` in `v1/companion_agent.js` or emit a tool call payload with `toolCallInfo.toolCall.displayName` set and `toolCallInfo.toolCall.toolDisplayName` omitted, then open the `Tool history` tab inside `<agent-assist-companion-agent>`.

## 2026-09-18 · Non-empty suggestedWorkflows forces tH() === true in xz() and replaces guidance or reactive answers

Service: Agent Assist UI Modules, `v1/companion_agent.js` (SHA-256 `24091679c37162af09a5b5d23e00067b21a3d0345e9f06b861538a2a347eb9df`)
Seen: The suggestion dispatcher in `v1/companion_agent.js` evaluates `xz() = tH() || Ll()`, where `tH()` checks `suggestedWorkflows` / `workflowState` first and `Ll()` checks `guidances`, `reactiveResponse`, and `toolCalls`. If any coaching, reactive, or HITL suggestion frame includes a non-empty `suggestedWorkflows` list, `tH()` returns `true` and replaces the entire suggestion list with the workflow card. Emitting workflow snapshots on their own dedicated frame (`guidances: []`, unique `answerRecord` per step transition) while stripping `suggestedWorkflows` from coaching/reactive frames (`suggestedWorkflows: []`) keeps both the active workflow stepper and coaching/reactive/HITL cards mounted simultaneously.
See it again: Send a `generateCompanionSuggestionsResponse` containing both `guidances: [...]` and `suggestedWorkflows: [...]`; observe that only the workflow renders until `suggestedWorkflows` is cleared on the guidance frame.

## 2026-09-18 · Live Companion API emits a 2-pass sequence where Pass 1 has empty guidance text and triggers a blank UIM card

Service: Dialogflow Agent Assist Companion (`v2beta1` `AnalyzeContent` / Pub/Sub suggestion stream) paired with `v1/companion_agent.js`
Seen: When a guidance rule invokes a tool (`start_workflow`, `advance_workflow`, `get_member_context`), Dialogflow emits two suggestion frames for the same turn: Pass 1 carries the tool invocation (`guidances: [{title: "Agent Assist guidance", suggestedAction: null, suggestedReply: null, toolCalls: [...]}]`), and Pass 2 (~1.5s later) carries the populated coaching card (`suggestedAction` + `suggestedReply`). In `v1/companion_agent.js`, `s2()` checks `q.guidances?.length > 0`; if Pass 1 is forwarded with `suggestedAction: null`, UIM mounts a blank gray card. Pruning completed-tool-only guidance items whose `suggestedAction` and `suggestedReply` are both empty (while preserving `NEEDS_CONFIRMATION` HITL gates) eliminates the blank flash.
See it again: Trigger any tool-backed guidance rule against live Dialogflow Companion and inspect the raw Pub/Sub / `AnalyzeContent` frames before sanitization.

## 2026-09-18 · Live Companion API evaluates condition prompts against tool response JSON in conversation history

Service: Dialogflow Agent Assist Companion (`v2beta1`)
Seen: If a guidance rule's `condition:` says "The member asks about a pending contribution", the evaluator matches keywords present inside tool response payloads in the session context (for example `"pending_contribution": {"amount": 250.00}` inside `get_member_context`) even when the member's spoken utterance only asked about a card decline. Explicitly scoping `condition:` to "The member's latest spoken utterance explicitly asks about..." prevents false triggers from tool JSON context.
See it again: Call `get_member_context` for a member whose JSON payload contains a pending contribution during a card-decline turn and compare guidance triggers with and without spoken-utterance scoping in `condition:`.

## 2026-10-06 · Dialogflow `v2beta1` `companionAgentWorkflows` is gated by three independent project allowlists

Service: Dialogflow `v2beta1` (`https://dialogflow.googleapis.com/v2beta1/projects/{project}/locations/global/companionAgentWorkflows`) and Agent Assist Console (`console_server.gcl` / `ccai_assist.gcl`)
Seen: Enabling the Workflow tab in the Agent Assist UI (`project_level_agent_assist_companion_agent_workflow_ui_enabled` in `console_server.gcl`) does not by itself open the REST API or runtime orchestrator. The REST collection also requires the OnePlatform `CCAI_GA` visibility label (`//cloud/api_governance/service_Configs/dialogflow/visibility.scl` — returns HTTP 404 HTML when absent, as on `losoya-demo-1` and `google.com:nextgen-sandbox`) and `_enable_companion_agent_workflow_project_ids` in `ccai_assist.gcl` (returns HTTP 400 `"CreateCompanionAgentWorkflow is not enabled for project ..."` when absent). `gecx-champions` (`244140459220`) has all three enabled in `locations/global`.
See it again: Call `GET https://dialogflow.googleapis.com/v2beta1/projects/{project}/locations/global/companionAgentWorkflows` with `X-Goog-User-Project: {project}` across `losoya-demo-1` (404 HTML), `google.com:nextgen-sandbox` (404 HTML), and `gecx-champions` (200 JSON).

## 2026-10-06 · `companionAgentWorkflows` require `:publish` with `{"markLive": true}` and `END_OF_UTTERANCE` trigger event

Service: Dialogflow `v2beta1` `companionAgentWorkflows` and `companionAgents` (`locations/global` in `gecx-champions`)
Seen:
1. `CreateCompanionAgentWorkflow` and `UpdateCompanionAgentWorkflow` write only to the `DRAFT` state (`publishedVersionId: ""`). `AnalyzeContent` fetches only the `LIVE` workflow version (`CompanionAgentWorkflowVersionService::GetLiveWorkflowVersion`), so an unpublished workflow never triggers at runtime until `POST .../companionAgentWorkflows/{id}:publish` is called with `{"markLive": true}`.
2. Linking a workflow to `CompanionAgent.companionAgentWorkflowSpecs[]` requires `proactiveEnabled: true`; setting `proactiveEnabled: false` fails validation with HTTP 400 `"Proactive execution must be enabled for workflow spec"`.
3. `CompanionAgent.skillConfigs[].guidanceSkillConfig` rejects `skillTriggeringEvent: "SKILL_TRIGGERING_EVENT_UNSPECIFIED"` when updating a workflow-enabled agent and requires `skillTriggeringEvent: "END_OF_UTTERANCE"` on the parent `SkillConfig` alongside `"executionMode": "PARALLEL"`.
See it again: Create or update a `companionAgentWorkflow` and link it to a `companionAgent` in `projects/gecx-champions/locations/global` without calling `:publish` (`{"markLive": true}`), or with `proactiveEnabled: false`.

## 2026-10-06 · Google UIM `v1/companion_agent.js` view-slot precedence (`xz() = tH() || Ll()`) and workflow title lookup

Service: Agent Assist UI Modules (`https://www.gstatic.com/agent-assist-ui-modules/v1/companion_agent.js`, bundle `20260327_RC00`)
Seen: The Companion Agent UIM component renders a single top-level view slot (`xz() = tH() || Ll()`), where `tH()` renders `<companion-agent-next-best-action-container>` whenever any item in `guidances[]` has a non-empty top-level `suggestedAction` or `suggestedReply`, and `Ll()` renders `<companion-agent-active-workflow>` only when `tH()` is null and `guidances[]` contains an item with `workflowState.workflowDetails.steps` (`status: "IN_PROGRESS" | "COMPLETE"`). If a server push includes both top-level `suggestedAction`/`suggestedReply` and `workflowState`, `tH()` wins and `<companion-agent-active-workflow>` does not mount. Furthermore, `Ll()` resolves the workflow header title by matching `workflowState.workflowDetails.workflow` against a co-located `suggestedWorkflows: [{"workflow": "<id>", "displayName": "<title>"}]` entry on the same guidance item.
See it again: Inspect `xz()`, `tH()`, and `Ll()` in `https://www.gstatic.com/agent-assist-ui-modules/v1/companion_agent.js`, or emit a socket `analyze-content-response` event carrying `workflowState` with and without top-level `suggestedAction` and `suggestedWorkflows`.

## 2026-10-06 · Dialogflow `messages:batchCreate` on an `AUTOMATED_AGENT` participant fails with HTTP 500 if >1 message is batched per call

Service: Dialogflow `v2beta1` (`POST .../conversations/{id}/messages:batchCreate`)
Seen: When replaying prior virtual-agent (`AUTOMATED_AGENT`) and caller (`END_USER`) transcript turns onto a newly created Dialogflow conversation before transitioning `conversationStage` from `VIRTUAL_AGENT_STAGE` to `HUMAN_ASSIST_STAGE`, sending multiple messages in a single `messages:batchCreate` request triggers HTTP 500 `INTERNAL: "Failed to ingest message for Companion Agent. Reason: INTERNAL: Graph is already started."`. Sending one message per `messages:batchCreate` request sequentially with monotonically increasing RFC3339 `sendTime` ($t_0 + 2\text{s} \cdot i$), followed by `conversations:ingestContextReferences` (`updateMode: "OVERWRITE"`) and `PATCH conversationStage = HUMAN_ASSIST_STAGE`, succeeds deterministically.
See it again: Create a conversation in `VIRTUAL_AGENT_STAGE` with an `AUTOMATED_AGENT` participant and call `messages:batchCreate` with 2+ messages in a single `requests` array vs. 1 message per request.

## 2026-10-06 · `BidiStreamingAnalyzeContent` Gemini ASR enforces a 120s input audio cap and requires 0.25s active silence primers

Service: Dialogflow `v2beta1` `ParticipantsAsyncClient.bidi_streaming_analyze_content` with Gemini ASR speech recognizer
Seen:
1. Gemini ASR models enforce a 120-second input audio limit (`INVALID_ARGUMENT: Maximum recognition duration of 120 seconds exceeded`), which terminates streams LONG before classic 900s STT limits. Rotating `BidiStreamingAnalyzeContent` at `95.0s` (`ROTATION_GRACE_SECONDS = 15.0s`, hard cap `110.0s`) prevents mid-call stream drops.
2. When a speaker finishes an utterance and stops sending mic frames (or mutes), Vertex VAD stalls `is_final=True` unless continuous 100ms zero-byte LINEAR16 silence frames arrive every `0.25s` while `speaking` is `True` (dropping back to `3.0s` keepalive when idle).
3. Instantiating a new `ParticipantsAsyncClient` on every speaker switch closes the underlying gRPC channel and adds ~400–800ms TLS handshake latency; caching `ParticipantsAsyncClient` by `(endpoint, quota_project_id)` eliminates the stall.
See it again: Stream continuous mic audio past 120s on a Gemini-backed conversation profile without rotating at 95s, or pause speech after an utterance with a 3.0s silence keepalive interval vs. 0.25s.

## 2026-11-10 · Dialogflow `AnalyzeContent` rejects `assistQueryParams.isReactiveQuery = true` (`400 INVALID_ARGUMENT`), and regional WebChannel requires the unprefixed channel path

Service: Dialogflow `v2beta1` (`Participants.AnalyzeContent`, `Participants.StreamingReactiveCompanionSuggestions`, and `https://{location}-dialogflow-webchannel.googleapis.com`)
Seen:
1. Submitting a `HUMAN_AGENT` reactive query via `POST .../participants/{id}:analyzeContent` with `assistQueryParams.isReactiveQuery = true` now fails with HTTP 400 `INVALID_ARGUMENT: "is_reactive_query is not supported in AnalyzeContent. Use StreamingReactiveCompanionSuggestions instead."`.
2. Calling `/google.cloud.dialogflow.v2beta1.Participants/StreamingReactiveCompanionSuggestions` over HTTP/2 gRPC (`{location}-dialogflow.googleapis.com:443`) streams `responseChunk`, `intermediateToolCallEvents`, `answerRecord`, and `reactiveModeFinalResponse` directly; CES knowledge tool results may also carry `grounding_metadata.grounding_chunks` serialized inside `toolCallResult.content` JSON strings when top-level `reactiveModeFinalResponse.groundingMetadata` is empty.
3. On regional WebChannel hosts (`https://{location}-dialogflow-webchannel.googleapis.com/`), prefixing `$rpc/` (Cloud Console's `*.clients6.google.com` path) returns HTTP 404 HTML, whereas `POST https://{location}-dialogflow-webchannel.googleapis.com/google.cloud.dialogflow.v2beta1.Participants/StreamingReactiveCompanionSuggestions/channel?VER=8&MODE=init&RID=...&X-HTTP-Session-Id=gsessionid` returns HTTP 200 with a valid WebChannel session ID.
See it again: POST `{"textInput": {"text": "test", "languageCode": "en-US"}, "assistQueryParams": {"isReactiveQuery": true}}` to `.../participants/{id}:analyzeContent` (400 `INVALID_ARGUMENT`), or POST WebChannel `MODE=init` with and without `$rpc/` against `us-dialogflow-webchannel.googleapis.com`.
