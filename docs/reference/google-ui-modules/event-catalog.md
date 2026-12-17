# Event catalog

The Agent Assist UI Modules bus is a single `HTMLDivElement` stashed at `window._uiModuleEventTarget` (lazily created by `gf()`/init in common.js: `Re._uiModuleEventTarget||(Re._uiModuleEventTarget=document.createElement("div"))`, `Re` being `var Re=window`). Every UI-module event is a `CustomEvent` dispatched on and listened for on *that one element* — never on `document` or `window` directly, so anything dispatched elsewhere is silently dropped. The public API wraps this: `dispatchAgentAssistEvent(name, {detail})` → `_uiModuleEventTarget.dispatchEvent(new CustomEvent(name, {detail}))`, and `addAgentAssistEventListener(name, handler)` → `_uiModuleEventTarget.addEventListener(name, handler)`. Internally, common.js's minified equivalents are `V(name, detail, opts)` (dispatch) and `ef(name, opts)` / `ff(name, handler, opts)` (subscribe, RxJS-observable and raw-listener flavors respectively); companion.js carries its own compiled copy of the same helpers, renamed `vu` (dispatch), `tu`/`wu` (subscribe). All of them run the event name through a namespace resolver (`bf`/`qu`) that prefixes `"<namespace>."` when `config.uiModuleEventOptions.namespace` is set, so a namespaced deployment's real DOM event name is `"<namespace>.<event-name>"`, not the bare name below.

## Direction sets

common.js defines two `Set`s right after `Re.UiModulesConnector=Ll;`, near the string `"google-agent-assist-uim-event"`. They belong specifically to `Ul` — the **`ClientOnlyConnector`** class, common.js's lightweight cross-window/cross-iframe bridge (used when the UI modules and the real connector logic live in different frames and talk via `postMessage`, rather than the UI modules and connector running in the same document). They are **not** a partition of every event in the bundle — they are the connector's default cross-frame allow-list. Variable names: `Pl` = egress set, `Ql` = ingress set; on the `Ul` instance they're assigned to `this.Ec` (egress) and `this.Fc` (ingress) unless the caller overrides via `config.allowedEvents.{egress,ingress}`.

- **Egress (`Pl`, `this.Ec`)** — events the module side dispatches locally on `_uiModuleEventTarget`; the `ClientOnlyConnector` listens for exactly these (via `ff`) and, on catching one, `postMessage`s it *out* to the external connector window/frame (`this.wa.postMessage(...)` or `targetWindow.postMessage(...)`). These are all module→connector actions/requests.
- **Ingress (`Ql`, `this.Fc`)** — events arriving *in* via `postMessage` (`eventType==="google-agent-assist-uim-event"`) that the `ClientOnlyConnector` is allowed to re-dispatch onto the local `_uiModuleEventTarget` so in-frame UI modules can subscribe to them. These are all connector→module responses/notifications.

Verbatim from common.js (each is a single space-joined string literal, `.split(" ")`'d into the `Set` constructor):

```js
// egress — module → connector (Pl / this.Ec)
var Pl = new Set(
  "agent-coaching-response-selected analyze-content-requested companion-reactive-stream-request conversation-initialization-requested conversation-summarization-requested ingest-context-references-requested knowledge-assist-v2-answer-pasted patch-answer-record-requested search-knowledge-requested smart-reply-selected static-configuration-requested tool-action-requested".split(" ")
);
```

```js
// ingress — connector → module (Ql / this.Fc)
var Ql = new Set(
  "active-conversation-selected analyze-content-response-received api-connector-initialized companion-reactive-stream-chunk-received conversation-initialized conversation-profile-received conversation-summarization-received dialogflow-api-error ingest-context-references-response-received patch-answer-record-received search-knowledge-response-received smart-reply-follow-up-suggestions-received static-configuration-response-received tool-action-response-received".split(" ")
);
```

12 egress + 14 ingress = 26 of the bundle's 69 events are covered by this cross-frame allow-list; the other 43 are handled only when the UI modules and connector share a document (or are simply never forwarded across a `ClientOnlyConnector` boundary — see the `copy-to-clipboard` / `suggested-message-selected` rows below). Two egress members — `agent-coaching-response-selected` and `knowledge-assist-v2-answer-pasted` — appear **only** inside this Set string in both bundles; no `V()`/`vu()`/`ef()`/`tu()` call in v1common.js or v1companion.js dispatches or subscribes to them by literal name, meaning their actual producer lives in a sibling UI-module bundle (e.g. an agent-coaching or knowledge-assist-v2 module) not supplied for this analysis.

For every event **not** in these two sets, direction is inferred from which side of the bundle dispatches vs. subscribes (common.js is exclusively connector code; companion.js is exclusively UI-module code) — see the Confidence section for how firmly each row rests on that inference.

## All events

69 distinct event names traced to a real dispatch, subscribe, or Set-membership site in the two bundles. "Direction" is module→connector (M→C, the module fires it and a connector consumes it) or connector→module (C→M, the connector fires it and the module consumes it). "Docs" is `yes` (listed in `ui-modules-events-documentation.html` / `custom-events.html` from the scratchpad), `bundle-only` (present in the bundle, absent from those docs), or `unknown`.

| Event name | Direction | Bundle | Docs | When it fires |
|---|---|---|---|---|
| active-conversation-selected | C→M (per Ql; consumed via `ef` in common, and via `tu` in companion) | both | yes | A conversation becomes the active one for the UI modules; kicks off conversation/participant loading. |
| agent-coaching-response-selected | M→C (Pl) | common (Set-only) | bundle-only | Agent selects/acts on an Agent Coaching suggestion. Producer not present in these 2 bundles (Set-membership only, no dispatch/subscribe site found). |
| analyze-content-requested | M→C (Pl; `ef`/`tu` subscribe, `vu` dispatch in companion) | both | yes | Module asks the connector to submit a Dialogflow `AnalyzeContent` request — e.g. a new chat turn from agent/customer, or (in companion.js) the companion agent kicking off analysis of new content. |
| analyze-content-response-received | C→M (Ql) | both | yes | **VERIFIED** (per task ground truth). Connector's `AnalyzeContent` response has arrived; detail is `{conversationName, payload:{nonce, response}}`. |
| answer-record-received | C→M (`V` dispatch in common) | common | yes | An `AnswerRecord` fetch (by name) has completed; detail carries `{conversationName, payload: AnswerRecord}`. |
| answer-record-requested | M→C (`ef` subscribe in common) | common | yes | Module asks the connector to fetch a specific `AnswerRecord` by `answerRecordName`. |
| api-connector-initialization-failed | C→M (dispatched via the generic connector-init loop's `V(bb)` using the `Ll.Hc` map entry `{cb:"api-connector-initialized", bb:"api-connector-initialization-failed"}`) | common | yes | The generic `Api` connector (`agentDesktop:"Api"`) failed `init()`. |
| api-connector-initialized | C→M (same generic-loop mechanism) | common | yes | The generic `Api` connector finished `init()` successfully. |
| article-search-requested | M→C (`ef` subscribe) | common | yes | Module asks the connector to run an Article Search (`queryText`). |
| article-search-response-received | C→M (`V` dispatch) | common | yes | Article Search results have come back; detail `{conversationName, payload: SearchArticlesResponse}`. |
| batch-create-messages-requested | M→C (`ef` subscribe) | common | yes | Module asks the connector to batch-create transcript messages without triggering suggestions. |
| batch-create-messages-response-received | C→M (`V` dispatch) | common | yes | The batch-create-messages call has completed. |
| companion-reactive-stream-chunk-received | C→M (Ql; `V`/`tu`) | both | bundle-only | One streamed chunk of a companion "reactive" (proactive/agentic) response has arrived over the underlying SocketIo transport; detail `{streamId, conversationName, payload}`. |
| companion-reactive-stream-request | M→C (Pl; `ef` subscribe in common, `vu` dispatch in companion) | both | bundle-only | Companion agent module opens a reactive/streaming request (`streamId`, `conversationName`); connector maps it to a `COMPANION_REACTIVE` socket stream. |
| complete-conversation-requested | M→C (`ef` subscribe) | common | yes | Module (or an integration) asks that the Dialogflow conversation be marked complete on the backend. |
| conversation-completed | C→M (`V` dispatch, both from the REST "complete" call and from the SocketIo `CONVERSATION_FINISHED` lifecycle notification) | common | yes | The conversation has been completed on the backend — either as a direct API response or a pushed lifecycle notification. |
| conversation-initialization-requested | M→C (Pl; `ef`/`V` — dispatched by the SocketIo path on `CONVERSATION_STARTED`, subscribed by the REST/Dialogflow connector to actually create/attach the conversation) | common | yes | A conversation should be initialized; can originate from the module or be re-raised internally when the event-based connector sees a socket "conversation started" notification. |
| conversation-initialized | C→M (Ql; also `ef`-subscribed internally by the SocketIo connector so it can join the socket room for that conversation) | both | yes | The Dialogflow conversation has been created/attached; detail `{conversation, participants}`. |
| conversation-model-received | C→M (`V` dispatch) | common | yes | The Dialogflow conversation model (by name) has been fetched. |
| conversation-model-requested | M→C (`ef` subscribe) | common | yes | Module asks the connector to fetch a conversation model by `modelName`. |
| conversation-profile-received | C→M (Ql) | common | yes | The Dialogflow `ConversationProfile` has been fetched. |
| conversation-profile-requested | M→C (`ef` subscribe) | common | yes | Module asks the connector to fetch the conversation profile by name. |
| conversation-started | C→M (`V` dispatch from the SocketIo lifecycle handler on `CONVERSATION_STARTED`) | common | yes | The SocketIo/event-based connector observed a `CONVERSATION_STARTED` lifecycle event from the backend. |
| conversation-summarization-received | C→M (Ql) | both | yes | A conversation summary suggestion has come back. |
| conversation-summarization-requested | M→C (Pl; also self-triggered internally after a `handoff-requested`) | both | yes | Module asks for a conversation summary; also auto-dispatched by the connector right before a human handoff if there are messages to summarize. |
| copy-to-clipboard | M→C-or-host (dispatched via `vu` in companion; **not** a member of Pl, so a default `ClientOnlyConnector` will not forward it across frames unless `allowedEvents.egress` is customized) | companion | bundle-only | Fires instead of writing to the clipboard directly when `generalConfig().clipboardMode === "EVENT_ONLY"` — hands `{textToCopy}` to the host page to handle the actual copy. |
| dialogflow-api-authentication-error | C→M (`V` dispatch, from both the REST fetch wrapper on HTTP 401 and the SocketIo `unauthenticated` socket event) | common | yes | A Dialogflow API call (or the socket connection) came back unauthenticated/401. |
| dialogflow-api-error | C→M (Ql) | both | yes | Any Dialogflow API call failed; detail includes a `source` enum naming which feature failed (e.g. `SMART_REPLY`, `ARTICLE_SEARCH`, `ANALYZE_CONTENT`, ...) and the `GoogleRpcStatus` error. |
| event-based-connection-established | C→M (`V` dispatch on the socket's `connect` event) | common | yes | The SocketIo/event-based connector's underlying WebSocket connection has connected. |
| event-based-connector-initialization-failed | C→M (generic connector-init loop, `Ll.Hc` map) | common | yes | The `SocketIo`-based event connector failed `init()`. |
| event-based-connector-initialized | C→M (generic connector-init loop) | common | yes | The `SocketIo`-based event connector finished `init()` successfully. |
| existing-conversation-loaded | C→M (`V` dispatch, on the 404-then-found fallback path of the conversation-init flow) | common | bundle-only | The requested conversation already existed (GET succeeded after the create attempt's 404 branch) and has been loaded; detail `{conversationName, payload:{conversation}}`. |
| genesys-cloud-connector-initialization-failed | C→M (explicit `V(bb)` in `Ll.prototype.Xf`, the Genesys-specific init subscription setup) | common | yes | The Genesys Cloud connector's subscription setup threw. |
| genesys-cloud-connector-initialized | C→M (explicit `V(cb)` in `Ll.prototype.Xf`) | common | yes | The Genesys Cloud connector's subscription setup succeeded. |
| get-conversation-requested | M→C (`ef` subscribe) | common | bundle-only | Module asks the connector to GET a `Conversation` resource by name (distinct from `conversation-profile-requested`/`conversation-model-requested`). |
| get-conversation-response-received | C→M (`V` dispatch) | common | bundle-only | The GET-conversation call has completed; detail `{conversation}`. |
| get-generators-received | C→M (`V` dispatch) | common | bundle-only | The list of configured Generators (summarization/translation, etc.) for the conversation profile has been fetched; detail `{conversationName, conversationProfileName, generators}`. |
| get-generators-requested | M→C (`ef` subscribe) | common | bundle-only | Module asks the connector to list the Generators available for the active conversation profile. |
| handoff-requested | M→C (`ef` subscribe) | common | bundle-only | Module requests a handoff to a human agent; handler also triggers `conversation-summarization-requested` if there are messages to summarize before handoff. |
| human-agent-transfer-initiated | C→M (`V` dispatch, from the SocketIo lifecycle handler on `HUMAN_INTERVENTION_NEEDED`) | common | yes | A virtual-agent-to-human-agent transfer has been initiated (pushed lifecycle notification). |
| ingest-context-references-requested | M→C (Pl; `ef` subscribe) | common | bundle-only | Module asks the connector to ingest context references (e.g. grounding/reference documents) into the conversation. |
| ingest-context-references-response-received | C→M (Ql) | common | bundle-only | The ingest-context-references call has completed; detail `{conversationName, payload}`. |
| interaction-monitoring-alerts-requested | M→C (`ef` subscribe) | common | bundle-only | Module asks the connector to list Interaction Monitoring alerts for the conversation. |
| interaction-monitoring-alerts-response-received | C→M (`V` dispatch) | common | bundle-only | Interaction Monitoring alerts have been fetched; detail `{conversationName, response}`. |
| interaction-monitoring-metrics-requested | M→C (`ef` subscribe) | common | bundle-only | Module asks the connector to fetch Interaction Monitoring metrics for the conversation. |
| interaction-monitoring-metrics-response-received | C→M (`V` dispatch) | common | bundle-only | Interaction Monitoring metrics have been fetched; detail `{conversationName, response}`. |
| knowledge-assist-v2-answer-pasted | M→C (Pl) | common (Set-only) | yes | A Knowledge Assist v2 answer was pasted into the agent's input box; documented, but its dispatch site is not present in these 2 bundles (Set-membership only — real producer is the knowledge-assist-v2 module bundle). |
| list-messages-requested | M→C (`ef` subscribe) | common | yes | Module asks the connector to list messages for a conversation. |
| list-messages-response-received | C→M (`V` dispatch) | common | yes | The list-messages call has completed. |
| live-person-connector-initialization-failed | C→M (generic connector-init loop) | common | yes | The LivePerson connector failed `init()`. |
| live-person-connector-initialized | C→M (generic connector-init loop) | common | yes | The LivePerson connector finished `init()` successfully. |
| new-message-received | C→M (`V` dispatch from the SocketIo `NEW_MESSAGE` handler; `tu` subscribe in companion) | both | yes | A new transcript `Message` has arrived over the event-based connector's socket. |
| new-recognition-result-received | C→M (`V` dispatch from the SocketIo handler) | common | bundle-only | A new (partial or final) speech recognition result has arrived; detail `{recognitionResult, publishTime, messageName, participantRole}`. |
| patch-answer-record-received | C→M (Ql) | both | yes | A `PATCH` on an `AnswerRecord` (e.g. recording agent feedback) has completed; detail `{conversationName, payload}`. |
| patch-answer-record-requested | M→C (Pl) | both | yes | Module asks the connector to `PATCH` an `AnswerRecord`; also self-dispatched internally as the "Undo" action handler on the `snackbar-notification-requested` fired after a successful patch. |
| search-knowledge-requested | M→C (Pl; `ef` subscribe) | common | yes | Module asks the connector to run a Search Knowledge request. |
| search-knowledge-response-received | C→M (Ql) | common | yes | Search Knowledge results have come back. |
| smart-reply-follow-up-suggestions-received | C→M (Ql) | common | yes | Follow-up Smart Reply suggestions generated after a prior Smart Reply was used have arrived. |
| smart-reply-selected | M→C (Pl; `ef` subscribe) | common | yes | Agent selected/clicked a Smart Reply chip; used to populate the agent's input box and to record answer feedback (`patch-answer-record-requested`). |
| snackbar-notification-requested | M→C (`V` dispatched internally by common.js itself as a UI directive, e.g. after answer-record feedback; also `tu`/`vu` in companion) | both | yes | Fire-and-forget request to show a toast/snackbar in the host UI; detail `{message, actionMessage?, actionHandler?}` — despite the "-requested" suffix this is an imperative command, not a request awaiting a `-received` response. |
| stateless-conversation-summarization-requested | M→C (`ef` subscribe) | common | yes | Module asks for a stateless (no persisted conversation) summary. |
| stateless-conversation-summarization-response-received | C→M (`V` dispatch) | common | yes | The stateless-summarization call has completed. |
| stateless-suggestion-requested | M→C (`ef` subscribe) | common | bundle-only | Module asks for a stateless suggestion (analogous to stateless summarization, but for a general suggestion feature). |
| stateless-suggestion-response-received | C→M (`V` dispatch) | common | bundle-only | The stateless-suggestion call has completed. |
| static-configuration-requested | M→C (Pl; `ef` subscribe) | common | bundle-only | Module asks the connector for its static/feature configuration. |
| static-configuration-response-received | C→M (Ql) | common | bundle-only | Static configuration has been resolved; detail `{configuredFeatures}`. |
| suggested-message-selected | M→C-or-host (dispatched via `vu`; **not** a Pl member, same cross-frame caveat as `copy-to-clipboard`) | companion | bundle-only | Agent selected/sent a companion-suggested message; detail `{message}`. |
| tool-action-requested | M→C (Pl; `ef` subscribe in common, `vu` dispatch in companion) | both | bundle-only | Companion agent module requests execution of a tool/action as part of an agentic workflow. |
| tool-action-response-received | C→M (Ql) | common | bundle-only | The tool-action execution has completed; detail `{conversationName, payload:{request, response}}`. |

## Request/response pairs

Pairs use the module's own naming: most are `<x>-requested` → `<x>-response-received`; a smaller group drops "response" and just uses `<x>-received`; a couple use a different past-participle instead of "received" entirely.

| Requested | Received / response | Notes |
|---|---|---|
| analyze-content-requested | analyze-content-response-received | **VERIFIED** pair (task ground truth). |
| answer-record-requested | answer-record-received | No "response" in the name. |
| article-search-requested | article-search-response-received | |
| batch-create-messages-requested | batch-create-messages-response-received | |
| companion-reactive-stream-request | companion-reactive-stream-chunk-received | Not "requested"/"received" — streaming, so "chunk-received" fires once per chunk. |
| complete-conversation-requested | conversation-completed | Different suffix (`-completed`, not `-received`); can also fire from a pushed lifecycle notification with no matching `-requested`. |
| conversation-initialization-requested | conversation-initialized *or* existing-conversation-loaded | Two possible outcomes depending on whether the conversation already existed (404-then-GET fallback). |
| conversation-model-requested | conversation-model-received | |
| conversation-profile-requested | conversation-profile-received | |
| conversation-summarization-requested | conversation-summarization-received | |
| get-conversation-requested | get-conversation-response-received | Bundle-only pair. |
| get-generators-requested | get-generators-received | No "response" in the name; bundle-only pair. |
| handoff-requested | *(none)* | No dedicated `-received`/`-completed` counterpart found; handler instead conditionally re-dispatches `conversation-summarization-requested`. |
| ingest-context-references-requested | ingest-context-references-response-received | Bundle-only pair. |
| interaction-monitoring-alerts-requested | interaction-monitoring-alerts-response-received | Bundle-only pair. |
| interaction-monitoring-metrics-requested | interaction-monitoring-metrics-response-received | Bundle-only pair. |
| list-messages-requested | list-messages-response-received | |
| patch-answer-record-requested | patch-answer-record-received | No "response" in the name. |
| search-knowledge-requested | search-knowledge-response-received | |
| stateless-conversation-summarization-requested | stateless-conversation-summarization-response-received | |
| stateless-suggestion-requested | stateless-suggestion-response-received | Bundle-only pair. |
| static-configuration-requested | static-configuration-response-received | Bundle-only pair. |
| tool-action-requested | tool-action-response-received | Bundle-only pair. |
| smart-reply-selected | *(none — see smart-reply-follow-up-suggestions-received)* | Not a strict pair: `smart-reply-selected` is the agent's UI action; `smart-reply-follow-up-suggestions-received` is a related-but-independent follow-up push, not this event's direct response. |
| snackbar-notification-requested | *(none)* | Named "-requested" but is a fire-and-forget UI command, not a data request; no response is expected. |
| knowledge-assist-v2-answer-pasted | *(none)* | Not a request; a fire-and-forget "this happened" notification. |
| agent-coaching-response-selected | *(none)* | Same — a UI-selection notification, not a request. |
| active-conversation-selected, conversation-started, conversation-completed, human-agent-transfer-initiated, new-message-received, new-recognition-result-received, dialogflow-api-error, dialogflow-api-authentication-error, event-based-connection-established, and all `*-connector-initialized`/`*-connector-initialization-failed` events | *(none)* | Push notifications / lifecycle or status events; nothing dispatches a matching `-requested` counterpart for these. |
| copy-to-clipboard, suggested-message-selected | *(none)* | Companion-only outputs with no connector-side counterpart in these bundles. |

## Not events

Strings that look event-shaped but are not dispatched on `_uiModuleEventTarget`, so don't chase them as bus events:

**Framework/library CSS classes and ARIA attribute names** — by far the largest bucket (hundreds of hits). Angular Material / MDC (`mat-*`, `mdc-*`, e.g. `mat-icon-button`, `mdc-dialog`), Angular CDK (`cdk-*`, e.g. `cdk-overlay-backdrop`, `cdk-focus-trap-anchor`), Angular core (`ng-*`, e.g. `ng-star-inserted`, `ng-trigger`), Google Material 3 typography classes (`gm3-*`, `gmat-*`), and every `aria-*` attribute name (`aria-label`, `aria-hidden`, etc.) are DOM/CSS plumbing, not events.

**App-authored CSS classes / component-internal identifiers that could be mistaken for a lifecycle event by name alone** — spot-checked and confirmed non-events:
- `dark-theme`, `dark-theme-active`, `system-theme`, `system-theme-active` — CSS theme classes; do **not** confuse with the documented `dark-mode-toggled` event (which is real, per docs, but not present in either of these two bundles — see Confidence).
- `conversation-not-started-container` — a CSS class for an empty state, unrelated to the real `conversation-started` event.
- `reactive-query-error`, `error-banner`, `error-snackbar`, `error-icon` — generic error-state CSS classes, not the real `dialogflow-api-error` event.
- `request-cancelled` — a CSS/state class on a cancel affordance, not an event.
- `loading-state`, `loading-container`, `empty-state`, `in-progress`, `in-progress-banner`, `chat-mode`, `proactive-mode` — generic UI state classes for the companion widget.
- `workflow-icon-error`, `workflow-icon-done`, `workflow-icon-pending`, `workflow-icon-active`, `workflow-icon-restart` — CSS classes for the companion workflow-stepper's icon states.
- `active-step`, `active-step-button`, `step-enter`, `step-leave`, `suggestion-enter`, `suggestion-leave` — animation/state CSS classes on the workflow stepper and suggestion crossfade.
- `snackbar` family (`simple-snackbar-*`, `mat-snack-bar-*`) — the Angular Material snackbar component's own CSS, distinct from the real `snackbar-notification-requested` event that triggers it.

**Socket.IO wire-channel names** (real string literals, genuinely passed to `.on()`/`.emit()` on the connector's Socket.IO client, but on a *different* event target than `_uiModuleEventTarget` — the raw WebSocket/Socket.IO channel between the `SocketIo`/event-based connector and its backend, one layer below the UI-module bus):
- `join-conversation`, `leave-conversation` — outbound `socket.emit(...)` calls to join/leave a conversation's socket room.
- `end-stream` — outbound `socket.emit("end-stream", {streamId})` to tear down a reactive stream.
- `stream-data`, `stream-error` — inbound `socket.on(...)` handlers; their payloads are what get repackaged into the real `companion-reactive-stream-chunk-received` / `dialogflow-api-error`-shaped bus events.
- `conversation-lifecycle-event`, `human-agent-assistant-event`, `new-message-event`, `new-recognition-result-notification-event` — inbound `socket.on(...)` channel names whose handlers actually dispatch the real bus events: `a.xf` (`conversation-lifecycle-event`) fires `conversation-started`/`conversation-initialization-requested`/`conversation-completed`/`human-agent-transfer-initiated` depending on payload type; `a.Wf` (`human-agent-assistant-event`) parses a pushed suggestion-results payload and fires `analyze-content-response-received`; `a.ng` (`new-message-event`) fires `new-message-received`; `a.Bg` (`new-recognition-result-notification-event`) fires `new-recognition-result-received`.

**postMessage protocol envelope `eventType` strings** used by the `ClientOnlyConnector`'s own handshake — the *wrapper* type, not the bus event name it's carrying (the real event name travels inside as `payload.title`):
- `google-agent-assist-uim-client-ping`, `google-agent-assist-uim-connector-pong` — cross-frame discovery ping/pong.
- `google-agent-assist-uim-event` — the envelope `eventType` for a forwarded bus event; `payload.title` is the actual event name, `payload.payload` its detail.
- `google-agent-assist-uim-message-channel` — the envelope for establishing the `MessageChannel` used for the ping/pong handshake.

**Angular Elements dynamic output bridge** — companion.js's custom-element wrapper does `h=new CustomEvent(h.name,{detail:h.value});g.dispatchEvent(h)` to surface an Angular `@Output()` as a DOM event *on the custom element itself* (not on `_uiModuleEventTarget`). `h.name` is whatever output name Angular Elements configured at build time — not a static string this analysis can enumerate, and a structurally different mechanism from the UIM bus entirely.

**Angular animation engine internals** — `animationend`, `animation-fallback` are DOM/Angular-animations events unrelated to Agent Assist.

## Confidence

**VERIFIED** (matches ground truth given for this task):
- The bus is `window._uiModuleEventTarget`, an `HTMLDivElement`, created lazily.
- `analyze-content-response-received` detail shape `{conversationName, payload:{nonce, response}}`.
- The `<x>-requested` → `<x>-received`/`<x>-response-received` naming convention (confirmed to hold for most, but not all, pairs — see exceptions in Request/response pairs).

**READ FROM BUNDLE** (directly traced to a specific dispatch/subscribe call site or Set literal in v1common.js or v1companion.js — high confidence, not independently run):
- Both `Pl` (egress) and `Ql` (ingress) Sets, extracted verbatim.
- The 4 dispatch/subscribe helper functions in common.js (`V`, `ef`, `ff`, `gf`) and their companion.js equivalents (`vu`, `tu`, `wu`).
- All 69 rows in the "All events" table, each with at least one literal-string call site (`V("name",...)`, `ef("name",...)`, `tu("name",...)`, `vu("name",...)`) or explicit Set membership. Two events (`agent-coaching-response-selected`, `knowledge-assist-v2-answer-pasted`) are Set-membership only — no dispatch/subscribe call site for them exists in either bundle, so their producer must live in a UI-module bundle not supplied for this task.
- The Socket.IO wire-channel names and postMessage envelope types in "Not events", and their handler wiring to real bus-event dispatches.
- The "Docs" column's `yes` values, cross-referenced against `/private/tmp/.../scratchpad/events.txt` and `custom-events.txt` (rendered from `ui-modules-events-documentation.html` and `custom-events.html`).

**INFERRED** (reasoned from naming convention and structural position, not from an explicit direction marker on that specific event):
- Direction for the ~43 events not covered by `Pl`/`Ql`, inferred from which bundle dispatches vs. subscribes to each (common.js = connector code, companion.js = module code) plus the `-requested`/`-selected`/`-pasted` (module→connector) vs. `-received`/`-initialized`/`-completed`/`-established`/`-error`/`-failed`/`-loaded`/`-initiated` (connector→module) suffix pattern. This pattern held with zero exceptions across every event checked, but it is a convention, not a rule enforced by the code.
- One-line "when it fires" descriptions for less-obvious events (`get-generators-*`, `interaction-monitoring-*`, `handoff-requested`, `tool-action-*`, `static-configuration-*`, `companion-reactive-stream-*`, `ingest-context-references-*`) are reasoned from the surrounding minified code (RxJS effect pipelines calling specific API methods) rather than from any comment or doc string — the bundle has no comments.
- `copy-to-clipboard` and `suggested-message-selected` direction is marked "module→connector-or-host" because they are dispatched from companion.js but have no subscriber found in either bundle and are not in the `Pl` egress allow-list, so whether/how a real deployment routes them depends on connector configuration this analysis can't see.

**Documented but absent from these two bundles** (found in `events.txt`/`custom-events.html`, searched for and NOT found anywhere in v1common.js or v1companion.js — likely live in other UI-module or connector bundles, e.g. a LivePerson-specific connector, not supplied here): `conversation-details-received`, `dark-mode-toggled`, `genesys-cloud-connector-access-token-received`, `virtual-agent-assist-response-message-selected`. `custom-events.html`'s own worked example also names an `analyze-content-received` event (no "-response-") which doesn't match the real `analyze-content-response-received` name used everywhere else in the docs and in the bundle — likely a documentation typo/inconsistency, not a separate real event; flagged here rather than silently dropped.
