# Agent Assist UI Modules — Connector & Event Bus

The UI Modules connector is a plain script (`v1common.js` and friends) that a host page loads and initializes independently of any UI Module element. It talks to the rest of the page exclusively through one shared `HTMLDivElement` event bus (`window._uiModuleEventTarget`), fans out to Dialogflow's REST API and/or a Socket.IO notifier server and/or a desk-specific SDK (LivePerson, Genesys Cloud), and optionally bridges that same bus across a window/iframe boundary via `postMessage`. UI Module widgets like `<agent-assist-companion-agent>` never instantiate a connector themselves — they only dispatch request events onto the bus and listen for response events, so the connector is a fully separate, swappable piece of plumbing.

## Events

All events are `CustomEvent`s dispatched on `window._uiModuleEventTarget`, optionally namespaced as `"<namespace>.<eventName>"` (see Shapes → `UiModuleEventOptions`). The table below covers bus/connector-lifecycle events only — not the large catalog of feature-request/response event pairs (`search-knowledge-requested`, `smart-reply-selected`, etc.), which belong to each feature module's own domain. The full default ingress/egress name lists are reproduced under "What you can push" for reference.

| Event | Direction | Fires when |
|---|---|---|
| `api-connector-initialized` / `api-connector-initialization-failed` | connector → module (bus) | After `UiModulesConnector.init()` sets up the always-on Api sub-connector's bus subscriptions. The Api connector has no real async setup, so this effectively fires immediately and never fails. |
| `event-based-connector-initialized` / `event-based-connector-initialization-failed` | connector → module (bus) | After the Socket.IO sub-connector's `.init()` resolves/throws (config: `eventBasedConfig.library === "SocketIo"`). Failure here does not reject `UiModulesConnector.init()` — it degrades gracefully. |
| `live-person-connector-initialized` / `live-person-connector-initialization-failed` | connector → module (bus) | After the dynamically-loaded `LivePersonConnector`'s `.init()` settles (config: `agentDesktop === "LivePerson"`). |
| `genesys-cloud-connector-initialized` / `genesys-cloud-connector-initialization-failed` | connector → module (bus) | After the dynamically-loaded `GenesysCloudConnector`'s `.init()` settles (config: `agentDesktop === "GenesysCloud"`). Fired **again** by `UiModulesConnector.initGenesysCloudConnectorSubscription()`, a separate method the host must call once the Genesys Cloud postMessage handshake is ready. |
| `event-based-connection-established` | connector → module (bus) | Underlying `socket.on("connect")` fires (Socket.IO transport connected/reconnected). No `detail`. |
| `dialogflow-api-authentication-error` | connector → module (bus) | Api connector: any REST call returns HTTP 401. Event-based connector: the socket emits `"unauthenticated"`. No `detail` in either case. |
| `dialogflow-api-error` | connector → module (bus) | Any REST call fails (surfaces via the Api connector's internal error store) or a Socket.IO `stream-request` errors out (`socket.on("stream-error")`). |
| `conversation-started` | connector → module (bus) | Socket.IO `conversation-lifecycle-event` with `type: "CONVERSATION_STARTED"`. Only parsed when `config.channel` is `"voice"` or `"omnichannel"`. |
| `conversation-initialization-requested` | connector → module (bus) | Dispatched alongside `conversation-started` (same payload) so a listener can trigger the Api connector's own conversation-create flow. |
| `conversation-completed` | connector → module (bus) | Socket.IO lifecycle `type: "CONVERSATION_FINISHED"`, **or** Api connector's `complete-conversation-requested` handler succeeding. |
| `human-agent-transfer-initiated` | connector → module (bus) | Socket.IO lifecycle `type: "HUMAN_INTERVENTION_NEEDED"`. |
| `new-message-received` | connector → module (bus) | Socket.IO `new-message-event` with `type: "NEW_MESSAGE"` (channel gated as above). |
| `new-recognition-result-received` | connector → module (bus) | Socket.IO `new-recognition-result-notification-event` with `type: "NEW_RECOGNITION_RESULT"` (channel gated as above). |
| `companion-reactive-stream-request` | host/module → connector (bus, ingress) | Host asks the event-based connector to open (or advance) a streaming Companion query. Connector emits Socket.IO `stream-request`. |
| `companion-reactive-stream-chunk-received` | connector → module (bus) | Socket.IO `stream-data` for a stream previously opened as `COMPANION_REACTIVE`. |
| `active-conversation-selected` | host → connector (bus, ingress) | Host tells every sub-connector which conversation is now active; Api connector uses it to lazily create/fetch that conversation. |
| `conversation-initialized` | connector → module (bus) | Api connector's conversation create/fetch flow resolves. |
| `google-agent-assist-uim-client-ping` (postMessage, not a bus event) | `ClientOnlyConnector` → every reachable frame | `connectorDetectionStrategy: "BROADCAST"`, once/second, up to 5 attempts, while no pong has been received. |
| `google-agent-assist-uim-connector-pong` (postMessage) | host frame → `ClientOnlyConnector` | Response a host-side bridge sends back to a ping (or unsolicited) to identify itself as the connector-hosting window. |
| `google-agent-assist-uim-message-channel` (postMessage, transfers a `MessagePort`) | `ClientOnlyConnector` → target window | Sent once a target window is known (`TARGETED`/default) or once a pong is received (`BROADCAST`), to hand over one end of a `MessageChannel` for all further bus-event traffic. |
| `google-agent-assist-uim-event` (postMessage or MessageChannel message) | either direction | Envelope carrying one forwarded bus event (see Shapes). |

### `detail` shapes

```ts
// api-connector-initialized / *-initialization-failed / event-based-connector-*
// live-person-connector-* / genesys-cloud-connector-*
// event-based-connection-established / dialogflow-api-authentication-error
detail: undefined  // CustomEvent has no detail at all

// dialogflow-api-error
interface DialogflowApiErrorDetail {
  source: DialogflowApiErrorSource;
  conversationName: string;
  error: { code?: number; message?: string; details?: unknown } | unknown; // raw error/rejection value
  data?: unknown; // extra context, shape depends on `source` (e.g. { nonce }, { name }, { generatorName })
}
type DialogflowApiErrorSource =
  | "INITIALIZATION" | "GET_CONVERSATION" | "COMPLETE_CONVERSATION"
  | "INGEST_CONTEXT_REFERENCES" | "GET_GENERATOR" | "ANALYZE_CONTENT"
  | "TOOL_ACTION_ANALYZE_CONTENT" | "SMART_REPLY" | "CONVERSATION_SUMMARIZATION"
  | "PATCH_ANSWER_RECORD" | "TYPE_UNSPECIFIED" | "ARTICLE_SEARCH" | "SEARCH_KNOWLEDGE"
  | "LIST_MESSAGES" | "BATCH_CREATE_MESSAGES" | "GENERATE_STATELESS_SUMMARY"
  | "GENERATE_STATELESS_SUGGESTION" | "LIST_INTERACTION_MONITORING_ALERTS"
  | "LIST_INTERACTION_MONITORING_METRICS" | "GET_CONVERSATION_PROFILE"
  | "GET_CONVERSATION_MODEL" | "COMPANION_REACTIVE_STREAM"
  | "AUTHORIZATION"; // source is force-overwritten to this when error.code === 403

// conversation-started / conversation-initialization-requested
interface ConversationLifecycleDetail { conversationName: string }

// conversation-completed
interface ConversationCompletedDetail { conversationName: string }

// human-agent-transfer-initiated
interface HumanAgentTransferDetail { conversationName: string }

// new-message-received — detail IS the raw newMessagePayload from the socket frame (message resource)
type NewMessageReceivedDetail = Record<string, unknown>; // Dialogflow Message resource, name/participant re-qualified to include region

// new-recognition-result-received
interface NewRecognitionResultDetail {
  recognitionResult: unknown;           // Dialogflow StreamingRecognitionResult-shaped object
  publishTime: string;
  messageName: string;                  // `${conversationName}/messages/${new_recognition_result_message_id}`
  participantRole: "END_USER" | "HUMAN_AGENT";
}

// companion-reactive-stream-request (ingress — what a host/module sends)
interface CompanionReactiveStreamRequestDetail {
  streamId: string;
  conversationName: string;
  payload: {
    nonce?: string;
    query?: unknown;                    // free-form text/context input
    suggestionInput?: {
      answerRecord?: string;
      action?: "CONFIRM" | "CANCEL" | "REVISE";
      parameters?: Record<string, unknown>;
    };
    cancellationTriggered?: boolean;
  };
}

// companion-reactive-stream-chunk-received (egress — what the connector emits per Socket.IO `stream-data`)
interface CompanionReactiveStreamChunkDetail {
  streamId: string;
  conversationName: string;
  payload: {
    isFinal?: boolean;
    answerRecord?: string;
    responseChunk?: string;
    status?: { code?: number; message?: string; details?: unknown };
    reactiveModeFinalResponse?: {
      response?: string;
      groundingMetadata?: {           // present only if the model grounded the answer
        webSearchQueries?: string[];
        groundingChunks?: unknown[];  // GroundingChunk[] — out of scope for this doc
        groundingSupports?: unknown[]; // GroundingSupport[] — out of scope for this doc
        searchEntryPoint?: { renderedContent?: string };
      };
    };
  };
}

// active-conversation-selected (ingress)
interface ActiveConversationSelectedDetail { conversationName: string }

// conversation-initialized (egress)
interface ConversationInitializedDetail {
  conversation: unknown;   // Dialogflow Conversation resource
  participants: unknown;   // map/array of Participant resources
}
```

### postMessage envelope (cross-frame bridge, `ClientOnlyConnector`)

```ts
// Every message that crosses a window boundary is one of these four shapes.
{ eventType: "google-agent-assist-uim-client-ping" }

{ eventType: "google-agent-assist-uim-connector-pong" }
// received via the `message` event; `event.source` is captured as the target window

{ eventType: "google-agent-assist-uim-message-channel" }
// sent with a MessagePort as the postMessage transfer-list argument (3rd arg), not in the payload itself

{
  eventType: "google-agent-assist-uim-event",
  title: string,     // the (possibly namespaced) bus event name
  payload: unknown,  // that event's `detail`
}
```

## Shapes

### `ConnectorConfig` (argument to `new window.UiModulesConnector().init(config)`)

| Field | Type | Controls |
|---|---|---|
| `channel` | scalar `string` (`"chat"` \| `"voice"` \| `"omnichannel"`, others accepted but untyped) | Gates which Socket.IO frames the event-based connector parses into `new-message-received` / `new-recognition-result-received` / conversation-lifecycle events. Only `"voice"`/`"omnichannel"` are recognized by that gate; anything else (including the default `"chat"`) is treated as not-voice. |
| `agentDesktop` | scalar `string` (`"Custom"` \| `"LivePerson"` \| `"GenesysCloud"` \| `"SalesForce"` \| `"GenesysEngageWwe"`) | Selects which desk-integration sub-connector to load. `"Custom"` loads none. `"LivePerson"`/`"GenesysCloud"` auto-load their script from a Google-hosted URL. `"SalesForce"`/`"GenesysEngageWwe"` are valid enum values with no auto-load wiring in this bundle — they only work if the host has already put `window.SalesForceConnector`/`window.GenesysEngageWweConnector` in place itself. |
| `agentDesktopSource` | scalar `string` (AgentDesktopSource enum: `AGENT_DESKTOP_SOURCE_UNSPECIFIED`, `AWS_CONNECT`, `FIVE9`, `GENESYS_CLOUD`, `LIVE_PERSON`, `NICE_CX_ONE`, `OTHER`, `SALESFORCE`, `TWILIO`, `ZENDESK`) | Overrides the participant's `agentDesktopSource` metadata sent on participant create/update. If omitted, derived from `agentDesktop` (`Custom→OTHER`, `LivePerson→LIVE_PERSON`, `SalesForce→SALESFORCE`, `GenesysCloud`/`GenesysEngageWwe→GENESYS_CLOUD`). |
| `conversationProfileName` | scalar `string` (`projects/{p}/locations/{l}/conversationProfiles/{c}`) | Used both to create conversations and, critically, to derive the Dialogflow REST region prefix (see "Dialogflow base-URL derivation" below). |
| `apiConfig` | message `ApiConfig` | REST transport settings for the Api sub-connector (and only the Api sub-connector). |
| `eventBasedConfig` | message `EventBasedConfig` | Socket.IO/notifier-server settings; presence of `eventBasedConfig.library` is what turns the event-based sub-connector on at all. |
| `uiModuleEventOptions` | message `UiModuleEventOptions` | Bus event namespacing, applied to every event this connector (and its sub-connectors) dispatches or subscribes to. |
| `omitScriptNonce` | scalar `boolean` | When loading a desk connector's script dynamically, skip copying the page's existing `<script nonce>` value onto the injected `<script>` tag. |
| `messageFilter` | scalar `function(MessageEvent): boolean` | **`ClientOnlyConnector` only.** Extra predicate a host can supply to reject postMessage frames before they're processed. |
| `targetWindow` | scalar `Window` | **`ClientOnlyConnector` only.** Required when `connectorDetectionStrategy: "TARGETED"`; the exact window to hand the `MessageChannel` port to. |
| `connectorDetectionStrategy` | scalar `string` (`"BROADCAST"` \| `"TARGETED"` \| `"CURRENT"`, default `"CURRENT"`) | **`ClientOnlyConnector` only.** `"CURRENT"` (default) posts the message-channel handshake straight to `window`. `"TARGETED"` posts it to `targetWindow`. `"BROADCAST"` pings every reachable ancestor/descendant frame once a second (5 tries) until one answers with a pong. |
| `allowedEvents` | message `AllowedEvents` | **`ClientOnlyConnector` only.** Overrides which bus event names are allowed to cross the postMessage boundary in each direction. Ingress and egress sets must not overlap — the constructor throws if they do. |
| `namespace` | scalar `string` | Convenience alias: `ClientOnlyConnector`'s constructor reads `a.namespace` directly (not nested under `uiModuleEventOptions`) to build its own `uiModuleEventOptions`. |

### `ApiConfig`

| Field | Type | Controls |
|---|---|---|
| `authToken` | scalar `string` | Sent **verbatim** as the `Authorization` header value on every Dialogflow REST call — no `Bearer ` prefix is added. Cannot be overridden by `headers`. |
| `customApiEndpoint` | scalar `string` (full base URL) | If set, replaces the entire derived `https://{region-}dialogflow.googleapis.com` origin. The request path is still appended to it. |
| `apiKey` | scalar `string` | Present on the config surface; **not read anywhere in the traced REST call path** (`Bf`/`Df` only ever use `authToken`). Left in Confidence as unconfirmed. |
| `headers` | repeated `[string, string]` tuples (**not** a plain object — an array of key/value pairs, `Object.entries()`-shaped) | Merged into every REST request's headers. Cannot override the hardcoded `Content-Type: application/json; charset=UTF-8` or `Authorization` headers — those are applied last and win. |

### `EventBasedConfig`

| Field | Type | Controls |
|---|---|---|
| `library` | scalar `string` (only `"SocketIo"` has a bundled implementation) | Whether/which event-based sub-connector loads at all. Any other value falls through to the same dynamic-script-load path used for desk connectors (`{library}Connector` looked up on `window`), so a host could in principle supply its own. |
| `notifierServerEndpoint` | scalar `string` (URL) | The Socket.IO server URL. If its `pathname` isn't `/`, that path + `/socket.io` is used as the Socket.IO client's `path` option (reverse-proxy support); otherwise Socket.IO's own default path is used. |
| `transport` | scalar `string`, comma-separated (e.g. `"websocket,polling"`) | Filtered against the allowed set `["polling","websocket"]`; if nothing survives, defaults to `["websocket","polling"]` (websocket preferred). |
| `socketIoConnectOpts` | scalar `object` (raw `socket.io-client` connect options) | Merged **over** the connector's own defaults (`secure: true`, `reconnection: false`, `auth: { token: authToken }`, computed `transports`) — so a host can override any of those, including turning built-in `reconnection` back on (the connector does its own backoff instead by default). |
| `backOffOpts` | message `BackOffOpts` | Reconnect/backoff tuning for the connector's own retry loop (separate from Socket.IO's own `reconnection`, which is left `false` unless overridden above). |

### `BackOffOpts` (all optional, `undefined` values in a partial object are dropped before merging over defaults)

| Field | Type | Default | Controls |
|---|---|---|---|
| initial delay | scalar `number` (ms) | `100` | Delay before the 1st reconnect attempt after a failed `io()` call. |
| max delay | scalar `number` (ms) | `5000` | Cap on the exponential backoff (`delay = min(maxDelay, delay*2)` each retry). |
| max retries | scalar `number` | `5` | After this many failed attempts, gives up and stops trying (`console.error`s; no bus event). |
| 4th field | scalar `number` | `2000` | Present in the defaults object; no call site in the traced code reads it by name — purpose unconfirmed. |

### `UiModuleEventOptions`

| Field | Type | Controls |
|---|---|---|
| `namespace` | scalar `string` | When set, every dispatch/subscribe on the bus uses `"{namespace}.{eventName}"` instead of the bare name. Lets multiple independent connector/module instances share one page without cross-talk. |

### `AllowedEvents` (`ClientOnlyConnector` only)

| Field | Type | Controls |
|---|---|---|
| `ingress` | repeated `string` (event names) | Which postMessage-delivered `google-agent-assist-uim-event` frames get re-dispatched onto the local bus. Defaults to a fixed 13-event set (see below). |
| `egress` | repeated `string` (event names) | Which local bus events get forwarded out via postMessage. Defaults to a fixed 12-event set (see below). Must not intersect `ingress`. |

Default **egress** set (module → host, `Pl`): `agent-coaching-response-selected`, `analyze-content-requested`, `companion-reactive-stream-request`, `conversation-initialization-requested`, `conversation-summarization-requested`, `ingest-context-references-requested`, `knowledge-assist-v2-answer-pasted`, `patch-answer-record-requested`, `search-knowledge-requested`, `smart-reply-selected`, `static-configuration-requested`, `tool-action-requested`.

Default **ingress** set (host → module, `Ql`): `active-conversation-selected`, `analyze-content-response-received`, `api-connector-initialized`, `companion-reactive-stream-chunk-received`, `conversation-initialized`, `conversation-profile-received`, `conversation-summarization-received`, `dialogflow-api-error`, `ingest-context-references-response-received`, `patch-answer-record-received`, `search-knowledge-response-received`, `smart-reply-follow-up-suggestions-received`, `static-configuration-response-received`, `tool-action-response-received`.

### `<agent-assist-companion-agent>` element attributes

| Attribute | Type | Default | Accepted values |
|---|---|---|---|
| `channel` | string | `"chat"` | Not validated at the element level; forwarded into bus event payloads (`participantRole`/channel-shaped fields elsewhere). |
| `reactive-api` | string | `"ANALYZE_CONTENT"` | `"ANALYZE_CONTENT"` (dispatches `analyze-content-requested` per query) or `"STREAMING"` (dispatches `companion-reactive-stream-request`/consumes `companion-reactive-stream-chunk-received` instead). |
| `disabled-features` | comma-separated string | none | Any of `AGENT_COACHING`, `COMPANION_AGENT`, `CONVERSATION_SUMMARIZATION`, `DIALOGFLOW_ASSIST`, `KNOWLEDGE_ASSIST`, `KNOWLEDGE_ASSIST_V2`, `KNOWLEDGE_SEARCH`, `LIVE_TRANSLATION`, `PROACTIVE_GENERATIVE_KNOWLEDGE_ASSIST`, `SMART_REPLY`, `TOOL`. Unrecognized tokens are dropped with a `console.error` naming them, not thrown.

## What you can push

**A host page can:**
- Instantiate `new window.UiModulesConnector()` and call `.init(config)` with the full `ConnectorConfig` above — this is the only supported way to stand the connector up; there is no auto-init.
- Call `.setAuthToken(token)` at any time to rotate credentials across every loaded sub-connector (the event-based connector will disconnect and reconnect its socket with the new token; the Api connector just swaps the header value for the next call).
- Call `.disconnect()` to tear every sub-connector down, `.getConnector(name)` (`"Api"` | `"SocketIo"` | `"LivePerson"` | `"GenesysCloud"`) to reach a sub-connector directly, `.subscribeToEventBasedConversation(name)` / `.unsubscribeFromEventBasedConversation(name)` to join/leave a conversation's Socket.IO room, and `.initGenesysCloudConnectorSubscription()` once the Genesys Cloud handshake is ready.
- Dispatch any of the ~24 `*-requested`/`active-conversation-selected` events the Api connector listens for directly onto `window._uiModuleEventTarget` (see the full ingress list above) to drive REST calls without going through any UI Module element at all.
- Push `companion-reactive-stream-request` to drive a streaming Companion query over the Socket.IO transport.
- Set `window._uiModuleFlags = { environment: "local"|"staging"|"prod", debug: true }` **before** the connector script loads — `environment` picks which CDN build of the LivePerson connector script gets fetched; `debug: true` makes every dispatched bus event `console.table`/`console.log` its name and payload.
- Stand up a second, independent bridge with `new window.ClientOnlyConnector(config).init()` to relay bus events across a window/iframe boundary, with its own namespace and its own ingress/egress allowlists.

**A host page cannot:**
- Make the Api connector send an `Authorization: Bearer <token>` header — the raw `authToken` string is always used as-is.
- Have `apiConfig.headers` override `Content-Type` or `Authorization` — those two are applied after the merge and always win.
- Get the connector to retry a REST call automatically on failure — only the Socket.IO transport has built-in backoff/retry; REST failures just dispatch `dialogflow-api-error` once.
- Un-name-space an event subscription/dispatch inconsistently — `addAgentAssistEventListener`/`dispatchAgentAssistEvent` both apply the same `bf(name, namespace)` transform, but there is **no** `removeAgentAssistEventListener` helper shipped, so removing a listener means reproducing that namespacing by hand against `window._uiModuleEventTarget.removeEventListener`.
- Select a working `agentDesktop: "SalesForce"` or `"GenesysEngageWwe"` purely through config — those enum values exist but this bundle never auto-loads a script for them; the corresponding `window.XConnector` must already exist.
- Change the Dialogflow REST path template or add query params outside what each internal API method already builds — `apiConfig.customApiEndpoint` only swaps the origin, not the path.

## Fully populated example

```js
// Healthcare-payer demo: member "Jane Alvarez", claims/pharmacy/deductible questions,
// event-based (voice) channel, Genesys Cloud desktop, cross-frame bridge for an
// iframe'd Companion widget. Every ConnectorConfig field is populated.

const connectorConfig = {
  channel: "voice",
  agentDesktop: "GenesysCloud",
  agentDesktopSource: "GENESYS_CLOUD",
  conversationProfileName:
    "projects/optum-payer-demo/locations/us-central1/conversationProfiles/member-support-v3",

  apiConfig: {
    authToken: "ya29.a0AfH6SMD3xN...memberSupportServiceAccountToken",
    customApiEndpoint: "", // leave empty to use derived https://us-central1-dialogflow.googleapis.com
    apiKey: "",            // accepted, currently unused by this connector build
    headers: [
      ["X-Payer-Tenant-Id", "optum-uhc-il"],
      ["X-Member-Session-Id", "sess_8f21c9d0-jane-alvarez"],
    ],
  },

  eventBasedConfig: {
    notifierServerEndpoint: "https://notifier.member-support.optum-demo.internal",
    transport: "websocket,polling",
    library: "SocketIo",
    socketIoConnectOpts: {
      reconnection: false, // let the connector's own backOffOpts drive retries instead
      auth: { token: "ya29.a0AfH6SMD3xN...memberSupportServiceAccountToken" },
    },
    backOffOpts: {
      // 4 numeric knobs, in declaration order: initialDelayMs, maxDelayMs, maxRetries, (unconfirmed 4th)
      initialDelayMs: 250,
      maxDelayMs: 8000,
      maxRetries: 8,
    },
  },

  uiModuleEventOptions: {
    namespace: "member-support-widget",
  },

  omitScriptNonce: false,
};

// --- bring the connector up ---
const connector = new window.UiModulesConnector();
await connector.init(connectorConfig);

// --- tell it which conversation is live, and join its Socket.IO room ---
const conversationName =
  "projects/optum-payer-demo/locations/us-central1/conversations/conv_jane_alvarez_0091";

window._uiModuleEventTarget.dispatchEvent(
  new CustomEvent("member-support-widget.active-conversation-selected", {
    detail: { conversationName },
  })
);
connector.subscribeToEventBasedConversation(conversationName);

// --- push a member question through the REST (ANALYZE_CONTENT) path ---
window._uiModuleEventTarget.dispatchEvent(
  new CustomEvent("member-support-widget.analyze-content-requested", {
    detail: {
      conversationName,
      conversationId: "conv_jane_alvarez_0091",
      participantRole: "HUMAN_AGENT",
      nonce: "req-claim-status-001",
      request: {
        textInput: {
          companionQuery:
            "Member Jane Alvarez (ID MBR-778812) is asking why claim CLM-2026-004471 " +
            "for her cardiology visit was denied, and whether her $1,500 annual " +
            "deductible has been met — she's also asking if her Lisinopril 10mg " +
            "refill at the CVS on Halsted St is covered under her pharmacy benefit.",
        },
      },
    },
  })
);

// --- or drive the same question through the streaming (Socket.IO) path ---
connector.getConnector("SocketIo").getSocket()?.emit; // raw socket also reachable if needed
window._uiModuleEventTarget.dispatchEvent(
  new CustomEvent("member-support-widget.companion-reactive-stream-request", {
    detail: {
      streamId: "conv_jane_alvarez_0091:streaming_reactive_companion_suggestions",
      conversationName,
      payload: {
        nonce: "req-claim-status-002",
        query: {
          companionQuery:
            "Has member MBR-778812's $1,500 deductible been met, and is claim " +
            "CLM-2026-004471 (cardiology, $342.00) covered under plan PLN-GOLD-500?",
        },
      },
    },
  })
);

// --- listen for the answers ---
window._uiModuleEventTarget.addEventListener(
  "member-support-widget.analyze-content-response-received",
  (e) => console.log("ANALYZE_CONTENT answer", e.detail)
);
window._uiModuleEventTarget.addEventListener(
  "member-support-widget.companion-reactive-stream-chunk-received",
  (e) => console.log("STREAMING chunk", e.detail)
);
window._uiModuleEventTarget.addEventListener(
  "member-support-widget.dialogflow-api-error",
  (e) => console.error("Dialogflow error", e.detail.source, e.detail.error)
);

// --- rotate the auth token mid-session (e.g. on refresh) ---
connector.setAuthToken("ya29.a0AfH6SMD3xN...ROTATED-memberSupportServiceAccountToken");

// --- cross-frame bridge: the Companion widget lives in an iframe on a different origin ---
const bridge = new window.ClientOnlyConnector({
  namespace: "member-support-widget",
  connectorDetectionStrategy: "BROADCAST",
  targetWindow: undefined, // only required for "TARGETED"
  messageFilter: (event) => event.origin === "https://iframe.member-support.optum-demo.internal",
  allowedEvents: {
    egress: ["analyze-content-requested", "companion-reactive-stream-request", "active-conversation-selected"],
    ingress: ["analyze-content-response-received", "companion-reactive-stream-chunk-received", "dialogflow-api-error"],
  },
});
bridge.init();

// --- the custom element itself, driven by the same bus ---
// <agent-assist-companion-agent
//   channel="voice"
//   reactive-api="STREAMING"
//   disabled-features="SMART_REPLY,LIVE_TRANSLATION">
// </agent-assist-companion-agent>

// --- host flags, set before the connector script tag loads ---
window._uiModuleFlags = { environment: "prod", debug: false };
```

## Confidence

**VERIFIED** (ground truth supplied, confirmed consistent with the bundle):
- `window._uiModuleEventTarget` is an `HTMLDivElement` (`document.createElement("div")`), not `document`/`window`; events elsewhere are inert.
- `Re.UiModulesConnector` (`Re = window`) is the connector class; `_uiModuleEventTarget.addEventListener` is the subscribe path; names may be namespaced `"<namespace>.<event>"` via `uiModuleEventOptions.namespace`.
- The postMessage envelope `{eventType:"google-agent-assist-uim-event", title, payload}` plus `"google-agent-assist-uim-connector-pong"` exist exactly as described.
- `window._uiModuleFlags = {environment}` is read at load time.
- `Authorization: <authToken>` is sent verbatim, no `Bearer` prefix.
- Config shape `channel, agentDesktop, agentDesktopSource, conversationProfileName, apiConfig{authToken, customApiEndpoint, apiKey, headers}, eventBasedConfig{notifierServerEndpoint, transport, library, socketIoConnectOpts, backOffOpts}, uiModuleEventOptions{namespace}` — every key confirmed present and consumed (except `apiKey`, see below).
- Four connector variants (api, event-based, genesys-cloud, live-person) — confirmed as the four sub-connector keys in `UiModulesConnector`'s internal map (`Ll.Hc` / `Ll.T`), keyed `"Api"`, `"SocketIo"`, `"GenesysCloud"`, `"LivePerson"`.
- `<agent-assist-companion-agent>` attributes `channel` (default `"chat"`), `reactive-api` (default `"ANALYZE_CONTENT"`, alt `"STREAMING"`), `disabled-features` — confirmed via the Angular `inputs:` metadata (`aX.da`) with exact alias strings.

**READ FROM BUNDLE** (traced directly, high confidence):
- `UiModulesConnector` (`Ll`) surface: `init(config)`, `setAuthToken(token)`, `disconnect()`, `getConnector(name)`, `subscribeToEventBasedConversation`/`unsubscribeFromEventBasedConversation`, `initGenesysCloudConnectorSubscription()`. Only the Api sub-connector is unconditional; `agentDesktop`/`eventBasedConfig.library` gate the other two.
- `Api` and `SocketIo` sub-connector classes (`Sk`, `El`) ship inside `v1common.js`; `LivePersonConnector`/`GenesysCloudConnector` are **not** bundled — they're fetched from Google-hosted script URLs (`https://www.gstatic.com/agent-assist-ui-modules/{,staging/}{live_person|genesys_cloud}_connector.js`, environment picked by `_uiModuleFlags.environment`) and expected to register themselves as `window.LivePersonConnector`/`window.GenesysCloudConnector`.
- Dialogflow base-URL derivation: region = first capture of `/^projects\/[^/]+\/locations\/([^/]+)/` against `conversationProfileName` (falls back to `"global"`); base = `apiConfig.customApiEndpoint || "https://" + (region !== "global" ? region + "-" : "") + "dialogflow.googleapis.com"`.
- `headers` is an **array of `[key, value]` tuples**, not a plain object; merge order is request-internal headers → `apiConfig.headers` → hardcoded `Content-Type`/`Authorization` (which always win).
- HTTP 401 → `dialogflow-api-authentication-error` (no detail); any REST error → `dialogflow-api-error` with `{source, conversationName, error, data}`; `error.code === 403` forces `source` to `"AUTHORIZATION"` regardless of the originating call.
- Socket.IO client events handled: `connect`, `unauthenticated`, `human-agent-assistant-event`, `conversation-lifecycle-event`, `new-message-event`, `new-recognition-result-notification-event`, `stream-data`, `stream-error`, plus the `io`-level `reconnect`. Client emits: `join-conversation`, `leave-conversation`, `stream-request`, `end-stream`.
- `notifierServerEndpoint`'s URL path (if not `/`) becomes `{path}/socket.io` as the Socket.IO client's `path` option.
- `eventBasedConfig.transport` is a comma-separated string filtered against `["polling","websocket"]`, default `["websocket","polling"]`.
- Backoff defaults `{100, 5000, 5, 2000}` (initial delay ms, max delay ms, max retries, unlabeled 4th); exponential doubling capped at max delay; gives up silently (console error only) past max retries.
- `Re.ClientOnlyConnector` (`Ul`) is a **separate, standalone export** implementing the entire postMessage/cross-frame bridge (ping/pong/broadcast discovery, `MessageChannel` handoff, `allowedEvents.ingress`/`egress` filtering with an overlap check that throws). `UiModulesConnector` itself does not use `postMessage` at all — the bridge is opt-in and independent.
- `window.dialogflowApiService` is set (in the Api sub-connector's constructor) to the raw REST client instance (`conversationsApi`, `participantsApi`, `suggestionsApi`, etc.) — an undocumented escape hatch to call Dialogflow endpoints directly, bypassing the bus.
- `disabled-features` values are validated against a fixed 11-entry list; unrecognized tokens are dropped with a named `console.error`, not thrown.
- `omitScriptNonce` controls whether a dynamically injected connector `<script>` tag copies the page's existing `<script nonce>` value.
- `agentDesktop` accepts `"SalesForce"` and `"GenesysEngageWwe"` as enum values (used for the `agentDesktopSource` default-mapping table), but neither has a `Ll.Hc` entry, so neither auto-loads a script in this bundle — they'd only work if the host preloaded `window.SalesForceConnector`/`window.GenesysEngageWweConnector` itself. A `genesys_engage_wwe_connector.js` asset URL exists in the bundle's trusted-types allowlist, suggesting this is a real, if less automatic, path.

**INFERRED** (best-effort reasoning, not directly confirmed — treat as a guess):
- The 4th `backOffOpts` field (default `2000`) — present in the defaults object but no call site in the traced code reads it by name; its purpose (possibly a connect timeout) is unconfirmed.
- `apiConfig.apiKey` — accepted on the config surface per the ground-truth facts, but no code path in this bundle reads `config.apiConfig.apiKey`; it may be consumed by a different build/backend, or reserved.
- A `namespace` signal exists on the inner Angular component behind `<agent-assist-companion-agent>` (separate from `uiModuleEventOptions.namespace` on the connector side), but it is not among the three documented `@Input`s on the custom element itself, and its wiring source wasn't fully traced — treat `<agent-assist-companion-agent>` as unable to set a bus namespace via attribute today.
- `connectorDetectionStrategy: "CURRENT"` is the literal default string used internally, but no code comment states its intended semantics beyond "post the message-channel handshake straight to `window`" — the name/behavior pairing is inferred from the switch statement, not documented.
- Values other than `"chat"`/`"voice"`/`"omnichannel"` for `channel` are not rejected anywhere traced, so the field may accept an open string set beyond what's shown here.
