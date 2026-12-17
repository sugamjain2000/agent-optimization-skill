# Reactive Chat ("Your assistant")

The reactive half of Agent Assist Companion is the free-text chat panel an agent types into directly — as opposed to the proactive suggestion feed. It lives inside `<companion-agent-reactive-container>` (the 4-tab shell: assistant / summarize / tool_history / settings) as the `<companion-agent-chat>` component, and is driven entirely off `window._uiModuleEventTarget` CustomEvents. Two mutually-exclusive backends exist behind the `reactive-api` attribute on the root `<agent-assist-companion-agent>` element: `ANALYZE_CONTENT` (request/response over the normal analyze-content pipe) and `STREAMING` (Socket.IO-backed chunked responses through a notifier server). Everything below is reverse-engineered from `v1common.js` (`common.js`, the connector) and `v1companion.js` (`companion_agent.js`, the element), byte-offsets kept in parentheses for anyone re-verifying.

## Events

All events are `CustomEvent`s on the shared bus. "UI→connector" means the Angular component/store dispatches it and `v1common.js`'s `UiModulesConnector` (class `Ll`, alias `El` for the Socket.IO transport) subscribes; "connector→UI" is the reverse. `v1common.js` keeps two literal allow-lists that back this split: `Pl` (the "*-requested" set the connector subscribes to) and `Ql` (the "*-received"/status set it dispatches) — both found verbatim around byte 388974 of `v1common.js`.

| Event | Direction | When it fires |
|---|---|---|
| `analyze-content-requested` | UI → connector | Agent submits composer text while `reactive-api="ANALYZE_CONTENT"` (Send click or Enter key). Also fires for non-reactive analyze-content traffic elsewhere in the module; the reactive panel filters to only the entries carrying `request.textInput.companionQuery`. |
| `analyze-content-response-received` | connector → UI | The backend's AnalyzeContent response for a prior request arrives. Matched to the pending request by `nonce`; if no `hj` entry has that nonce the reducer's `findIndex` returns `-1` and the update is dropped silently (`bX`, byte 1256541 area). |
| `companion-reactive-stream-request` | UI → connector | Three distinct triggers, disambiguated by which field of `payload` is set: (1) `query` — agent submits composer text while `reactive-api="STREAMING"`; (2) `cancellationTriggered:true` — agent clicks the cancel button on an in-flight streaming query; (3) `suggestionInput` — agent confirms/revises/cancels a tool suggestion surfaced inside a streaming answer. |
| `companion-reactive-stream-chunk-received` | connector → UI | The Socket.IO transport (`El`, `v1common.js`) received a `stream-data` frame for a stream whose registered kind is `"COMPANION_REACTIVE"`. One event per chunk. |
| `dialogflow-api-error` | connector → UI | Generic error bus shared by every module. Consumed via `uu(source, opts)` which filters `detail.source`. For reactive chat, `source` is `"ANALYZE_CONTENT"` (ANALYZE_CONTENT path) or `"COMPANION_REACTIVE_STREAM"` (STREAMING path, dispatched from the socket's `stream-error` handler). |
| `tool-action-requested` | UI → connector | Agent clicks Confirm/Revise/Cancel on a tool suggestion attached to an **ANALYZE_CONTENT** reactive answer. (STREAMING uses `companion-reactive-stream-request`'s `suggestionInput` branch instead — same semantic action, different transport.) |
| `patch-answer-record-requested` / `patch-answer-record-received` | UI → connector / connector → UI | Agent feedback (e.g. thumbs up/down, if wired by a host) patches the `answerRecord` a reactive answer came attached to. Not rendered anywhere inside `companion-agent-chat` itself — exposed by the shared store (`oU`) for a host or sibling component to use. |
| `copy-to-clipboard` | connector → host | Dispatched **instead of** touching `navigator.clipboard` when `generalConfig.clipboardMode === "EVENT_ONLY"`. See "Copy-to-clipboard" below — as shipped this is not wired to the reactive answer bubble itself. |
| `snackbar-notification-requested` | connector/UI → host | Generic toast request, consumed centrally by class `sG` (byte 535971). Used for the default "Copied to clipboard." toast and other module-wide notices (e.g. "Summary could not be saved"). |
| `suggested-message-selected` | UI → host | Emitted by the shared store's `dk()` method with the clicked suggestion's text. **Not fired by `companion-agent-chat`'s own template** — the only call site found (`.dk()` at byte ~888xxx / the `RU`-connected "next best action" widget) is a sibling suggested-workflow/next-best-action component that reuses the same store. Included here because the connector surface is shared with the reactive chat's store. |

### Event detail shapes

```ts
// analyze-content-requested
{
  conversationName: string;          // "projects/P/locations/L/conversations/C"
  conversationId: string;            // regex-captured from conversationName (qK)
  participantRole: "HUMAN_AGENT";
  nonce: string;                     // crypto.randomUUID() (fallback: custom v4-shaped generator, fn $J)
  request: AnalyzeContentRequest;    // serialized plain object, see Shapes: DM. Only textInput is populated by the composer.
}

// analyze-content-response-received
{
  conversationName: string;
  payload: {
    nonce: string;                   // correlates to the analyze-content-requested nonce
    response?: AnalyzeContentResponse; // Shapes: RM. Absent/undefined on some error paths.
  };
}

// companion-reactive-stream-request
{
  streamId: string;                  // `${conversationId}:streaming_reactive_companion_suggestions`
  conversationName: string;
  payload: {
    nonce: string;                   // generated fresh per call UNLESS the caller supplies one (cancel reuses the original query's nonce)
    query?: string;                  // set for a normal text query (fn `YU`)
    cancellationTriggered?: true;    // set for a cancel (fn `IR`) — nonce here is the ORIGINAL query's nonce so the reducer merges into the same list entry instead of creating a new one
    suggestionInput?: {              // set for confirm/revise/cancel of a tool suggestion (fn `zS`)
      action: "CONFIRM" | "CANCEL" | "REVISE";  // enum KL, Jr/vJ/lL respectively
      answerRecord?: string;
      parameters?: Record<string, unknown>;
      sendTime: string;              // ISO 8601, `new Date().toISOString()`
    };
  };
}

// companion-reactive-stream-chunk-received  (payload built at v1common.js byte 383829)
{
  streamId: string;
  conversationName: string;
  payload: {
    isFinal?: boolean;
    answerRecord?: string;
    // Exactly one of the next three is present per chunk (if/else-if in the connector):
    responseChunk?: string;                       // an incremental text delta
    status?: { code?: number; message?: string }; // terminal status; code follows google.rpc.Code (0=OK, 1=CANCELLED; anything else non-zero = error)
    reactiveModeFinalResponse?: {
      response?: string;              // full final answer text (may replace, not append to, accumulated chunks)
      groundingMetadata?: GroundingMetadata;  // see Shapes
    };
  };
}

// dialogflow-api-error
{
  conversationName: string;
  source: "ANALYZE_CONTENT" | "COMPANION_REACTIVE_STREAM" | string; // other modules use other source strings
  data: { nonce?: string; streamId?: string };   // whichever id correlates to the failed request
  error: { code?: number; message?: string };
}

// tool-action-requested  (fn `yS`, ANALYZE_CONTENT-side suggestion confirm/revise/cancel)
{
  conversationName: string;
  payload: {
    conversationId: string;
    participantRole: "HUMAN_AGENT";
    request: AnalyzeContentRequest;   // DM, with .suggestionInput = { action:"CONFIRM", answerRecord, parameters, sendTime }
  };
}

// copy-to-clipboard
{ textToCopy: string }

// snackbar-notification-requested
{
  message: string;
  actionMessage?: string;   // action button label
  duration?: number;        // ms; Infinity if falsy at the consumer (sG, byte 535971)
  actionHandler?: () => void;
}

// suggested-message-selected
{ message: string }
```

## Shapes

Class names are the module's own minified identifiers (`v1companion.js` unless noted). Each `.prototype.l()` (or bare object literal for enums) is the ground truth; `keys` lists every field, `L` marks repeated-message fields, `A` marks singular-message fields, anything in `keys` but neither `L` nor `A` is a scalar.

### Request side (ANALYZE_CONTENT)

**`DM` — AnalyzeContentRequest** (byte 665339)
| field | type | drives |
|---|---|---|
| textInput | message\<PM\> | **The only field the reactive composer populates**: `{textInput:{companionQuery: <agent's typed text>}}` |
| audioInput, audio | message\<GM\>, message\<FM\> | voice channel input, unused by text composer |
| eventInput | message\<IM\> | unused by reactive composer |
| intentInput | message\<JM\> | unused by reactive composer |
| suggestionInput | message\<NM\> | confirm/revise/cancel a tool suggestion (see NM below) |
| companionSuggestionInput | message\<HM\> | legacy/alternate suggestion-input shape, not used by this composer |
| cxCurrentPage, cxParameterScope, cxParameters | scalar / scalar / repeated | Dialogflow CX passthrough context, unused here |
| queryParams | message\<KM\> | timeZone/geoLocation/contexts, unused here |
| replyAudioConfig | message\<LM\> | TTS config, unused here |
| speechToTextInfo | message\<MM\> | unused here |
| text | message\<OM\> | plain-text alternative to textInput, not used by the reactive composer |
| toolResponses | message\<QM\> | unused by the composer's own send path |
| requestId, messageSendTime, obfuscatedExternalUserId | scalar | bookkeeping |

**`PM` — TextInput** (byte 883981) — all scalar, no submessages:
`companionQuery`, `enableSpellingCorrection`, `enableSplittingText`, `isAudioInput`, `languageCode`, `text`

**`NM` — SuggestionInput** (byte 874268): enum field `action: KL`; keys `action, answerRecord, cancel, intentInput, parameters, sendTime, textOverride`; `A: {intentInput: JM, textOverride: PM}`.

**`KL` — SuggestionAction enum**: `ACTION_UNSPECIFIED`, `CANCEL`, `CONFIRM`, `REVISE`.
> At the Socket.IO wire layer (`v1common.js`, byte ~610477) this same action is re-encoded to numeric codes for STREAMING: `CANCEL→1, REVISE→2, CONFIRM→3` — a private wire detail, not exposed on the DOM event.

### Response side (ANALYZE_CONTENT)

**`RM` — AnalyzeContentResponse** (byte 668189): `L: {endUserSuggestionResults: SM, humanAgentSuggestionResults: SM}` (both repeated); keys `automatedAgentReply, dtmfParameters, endUserSuggestionResults, humanAgentSuggestionResults, message, recordedAudioUri, replyAudio, replyText, toolCalls`; `A: {automatedAgentReply: TM, dtmfParameters: UM, message: VM, replyAudio: WM, toolCalls: XM}`.

**`SM` — SuggestionResult** (byte 877848): keys `error, generateCompanionSuggestionsResponse, generateSuggestionsResponse, suggestArticlesResponse, suggestConversationGuidancesResponse, suggestDialogflowAssistsResponse, suggestEntityExtractionResponse, suggestFaqAnswersResponse, suggestKnowledgeAssistResponse, suggestSmartRepliesResponse`; `A: {error: qN, generateCompanionSuggestionsResponse: NN, ...}`. **The reactive answer only ever lives under `generateCompanionSuggestionsResponse`.**

**`NN` — GenerateCompanionSuggestionsResponse** (byte ~888xxx region confirmed): keys `answerRecord, companionSuggestion, latestMessage, suggestionIndex`; `A: {companionSuggestion: CN}`.
> **VERIFIED gate**: a suggestion is discarded entirely unless `NN.answerRecord` is non-empty (checked by helper `LV`, byte 1169715 area) — matches the established fact.

**`CN` — CompanionSuggestion**: `L: {guidances: yN}`; keys `guidances, reactiveResponse`; `A: {reactiveResponse: BN}`.

**`BN` — ReactiveResponse** — the payload this whole document exists to describe: `L: {toolCalls: wN}`; keys `groundingMetadata, response, toolCalls`; `A: {groundingMetadata: zN}`.
| field | type | drives |
|---|---|---|
| response | scalar (string) | the answer text rendered in the agent-bubble |
| groundingMetadata | message\<zN\> | citations component (`companion-agent-grounding`) |
| toolCalls | repeated\<wN\> | renders a `companion-agent-tool` chip under the bubble |

**`wN` — ToolCall**: keys `[toolCallInfo]`; `A: {toolCallInfo: QN}`.
**`QN` — ToolCallResult wrapper**: keys `[toolCall, toolCallResult]`; `A: {toolCall: RN, toolCallResult: SN}`.
**`RN` — ToolCallInfo** (byte 891511): enum `state: NL`; keys `action, answerRecord, cesApp, cesTool, cesToolset, createTime, inputParameters, state, tool, toolDisplayDetails, toolDisplayName, triggeringInstruction`; `A: {triggeringInstruction: kM}`.
**`NL` — ToolCallInfo.State enum**: `STATE_UNSPECIFIED`, `TRIGGERED`, `NEEDS_CONFIRMATION`.
**`SN` — ToolCallResult** (byte 888296): keys `action, answerRecord, cesApp, cesTool, cesToolset, content, createTime, error, groundingMetadata, rawContent, tool`; `A: {error: uQ, groundingMetadata: zN}`.
> Tool call rendering/actions are owned in depth by the sibling tools doc; the above is only what a reactive answer attaches to its bubble.

**`zN` — GroundingMetadata** (byte 722443): `L: {groundingChunks: YN, groundingSupports: ZN}`; keys `groundingChunks, groundingSupports, searchEntryPoint, webSearchQueries`; `A: {searchEntryPoint: $N}`.
- `YN` — GroundingChunk: keys `[retrievedContext, web]`; `A: {retrievedContext: WN, web: XN}`.
  - `WN` — RetrievedContext: scalars `text, title, uri`.
  - `XN` — Web: scalars `domain, title, uri`.
- `ZN` — GroundingSupport: keys `[groundingChunkIndices, segment]`; segment is a `{startIndex, endIndex, text}` literal (class `aO`, byte 846632 area); `groundingChunkIndices` is a repeated int index into `groundingChunks`.
- `$N` — SearchEntryPoint (byte 846632): scalar `renderedContent`.
- `webSearchQueries`: repeated string.

**`qN` — Status/error** (byte 718771): keys `code, details, message`.
**`PP` — Participant** (byte 831411): enum fields `agentDesktopSource: DL`, `role: EL`; keys `agentDesktopSource, documentsMetadataFilters, languageCode, name, obfuscatedExternalUserId, role, sipRecordingMediaLabel`.
**`EL` — Participant.Role enum**: `AUTOMATED_AGENT`, `END_USER`, `HUMAN_AGENT`, `ROLE_UNSPECIFIED`.

### STREAMING-side status/grounding classes (`v1common.js`, jspb-lite style — same proto shapes, different code-gen)
- `Xk` — Status: `code, message, details` (byte 364488).
- `al` — GroundingMetadata: `webSearchQueries, searchEntryPoint, groundingChunks, groundingSupports` (byte 367181).
- `$k` — GroundingChunk: `web, retrievedContext`; sub-shapes `{uri,title,domain}` / `{uri,title,text}` (byte 366576, 370279 builder `el`).
- `bl` — GroundingSupport: `segment{startIndex,endIndex,text}, groundingChunkIndices` (byte 368473, builder `fl`).

Field-for-field these match `zN`/`YN`/`ZN`/`$N` above — the STREAMING notifier server and the ANALYZE_CONTENT REST response carry the same canonical GroundingMetadata proto, just deserialized by two different generated-code styles in the two bundles.

### UI-local shapes (not wire types — computed/derived state inside `companion-agent-chat`, class `PV`)

**Message-list item** (what `Zq()` — either `mV()` for STREAMING or `vR()` for ANALYZE_CONTENT — produces per row; consumed by template fns `EV`/`DV`):
```ts
{
  id: string;              // STREAMING: `${requestNonce}-query` / `${requestNonce}-response` (stable). ANALYZE_CONTENT: a FRESH random id ($J()) generated every recompute — not stable across renders.
  qh: RoleConfig;           // FK (role:"END_USER", align RIGHT, icon "person") for the agent's own typed query bubble, or GK (role:"HUMAN_AGENT", align LEFT, icon "headset_mic") for the answer bubble. Reused from the transcript module purely for its layout metadata — the literal role names do not mean "customer" here, they mean "which side of the chat this bubble sits on."
  content: { text: string[] };  // text[0] is the only element ever populated
  bg?: {
    loadingState?: "LOADING" | "LOADED" | "ERROR";  // ANALYZE_CONTENT query-side only
    error?: unknown;
    nT?: boolean;            // true = this answer was cancelled -> renders "You stopped this response" instead of text
    groundingMetadata?: GroundingMetadata;
    toolId?: string;         // truthy -> renders <companion-agent-tool [toolId]>
  };
}
```
No timestamp field is ever attached to a message-item; ordering is purely array order of the underlying request/response state (`hj` for ANALYZE_CONTENT, `gd` for STREAMING), which is itself insertion order.

**STREAMING reactive state machine**, `Eq()` (byte ~1173899, only meaningful when `reactiveApi()==="STREAMING"`):
```ts
function Eq(): "CANCELLED" | "API_ERROR" | "COMPLETED" | "CANCELLATION_TRIGGERED" | "STREAMING" | "AWAITING_FIRST_CHUNK" | null {
  if (reactiveApi() !== "STREAMING" || gd().length === 0) return null;
  const last = gd()[gd().length - 1];
  if (last.response?.status?.code === 1) return "CANCELLED";
  if (last.response?.status && last.response.status.code !== 0 && last.response.status.code !== 1
      && (last.response.status.code || last.response.status.message)) return "API_ERROR";
  if (last.response?.isFinal) return "COMPLETED";
  if (last.request.cancellationTriggered) return "CANCELLATION_TRIGGERED";
  if (last.response?.text) return "STREAMING";
  return "AWAITING_FIRST_CHUNK";
}
```
Names confirmed verbatim in the bundle — exactly the six states named in the task brief. `status.code` follows `google.rpc.Code` (`0=OK`, `1=CANCELLED`); any other non-zero code (with a code or message present) is `API_ERROR`.

Chunk-accumulation reducer, `JK(list, chunk)` (byte ~610477): appends `chunk.responseChunk` onto the last entry's `response.text` **unless** `request.cancellationTriggered` is already true (cancellation freezes further text growth even if a stray chunk still arrives); flips `isFinal` true on any of `isFinal`/`status`/`reactiveModeFinalResponse`; on a final chunk, `reactiveModeFinalResponse.response` — if present and the request wasn't cancelled — **replaces** the accumulated text outright (server-authoritative final answer, not just another delta). Once an entry's `response.isFinal` is true, the reducer is a no-op for any further chunk with that same streamId (`KK`, byte ~610871).

Derived booleans built on `Eq()`/`Vj()` and used by the template: `BG()` = `Eq()==="AWAITING_FIRST_CHUNK"`; `AG()` = `BG() || Eq()==="STREAMING"` (drives whether the Cancel button replaces the Send button); `yT()` = `AG() || Eq()==="CANCELLATION_TRIGGERED"` (drives whether Send is disabled). For ANALYZE_CONTENT, the parallel booleans are `iG()` (last `Vj()` entry's `loadingState==="LOADING"`) and `wR()` (walks `Vj()` backward for the first non-loading entry and returns an error string, see below).

**ANALYZE_CONTENT lifecycle** (reducer lives in the root element class `aX`, byte ~1256300 area — not the chat component itself):
1. `analyze-content-requested` observed → push `{nonce, request, loadingState:"LOADING"}` onto `hj`.
2. `analyze-content-response-received` observed → find the `hj` entry by `nonce`; merge in `{response, loadingState:"LOADED"}` (message.createTime defaulted to "now" if the backend omitted it). No match → dropped.
3. `dialogflow-api-error` with `source==="ANALYZE_CONTENT"` observed → find by `data.nonce`; merge in `{loadingState:"ERROR", error}`.

**`tS()`** (the error-banner text, byte ~1173780): `reactiveApi()==="STREAMING" ? nV() : wR()`.
- `nV()`: `"Latest reactive query failed"` iff `Eq()==="API_ERROR"`, else `null`.
- `wR()`: walks `Vj()` from the end, skipping entries still `"LOADING"`; on the first settled entry — `"Latest reactive query failed"` if it has `.error` or any `humanAgentSuggestionResults[].error`; `"No suggestions found"` if `loadingState==="LOADED"` and no suggestion passed the `answerRecord`-non-empty gate (`NV()`); otherwise no banner.

## What you can push

**Via the DOM event bus** (`window._uiModuleEventTarget`), a host can:
- Drive a query into either backend by dispatching `analyze-content-requested` (ANALYZE_CONTENT) or `companion-reactive-stream-request` with a `query` (STREAMING) — same detail shapes the composer itself uses, so a host script can literally impersonate the Send button.
- Inject an answer by dispatching `analyze-content-response-received` / `companion-reactive-stream-chunk-received` with a correlating `nonce`/`streamId` — useful for testing, since the reducers do no origin-checking, only nonce/streamId matching.
- Cancel an outstanding STREAMING query by dispatching `companion-reactive-stream-request` with `{payload:{nonce: <the original request's nonce>, cancellationTriggered:true}}`.
- Surface a toast via `snackbar-notification-requested`, or intercept clipboard writes by having `generalConfig.clipboardMode === "EVENT_ONLY"` and listening for `copy-to-clipboard`.

**Via attributes on `<agent-assist-companion-agent>`:**
- `reactive-api="ANALYZE_CONTENT"|"STREAMING"` (default `"ANALYZE_CONTENT"`).
- `channel="chat"|"voice"` (default `"chat"`).
- `disabled-features="COMPANION_AGENT,TOOL,..."` — a comma-separated subset of the enum `VJ` = `AGENT_COACHING, COMPANION_AGENT, CONVERSATION_SUMMARIZATION, DIALOGFLOW_ASSIST, KNOWLEDGE_ASSIST, KNOWLEDGE_ASSIST_V2, KNOWLEDGE_SEARCH, LIVE_TRANSLATION, PROACTIVE_GENERATIVE_KNOWLEDGE_ASSIST, SMART_REPLY, TOOL` (byte ~1252533, `XJ`/`VJ`). Passing `COMPANION_AGENT` here is the documented way to suppress the "Your assistant" tab entirely; anything not in `VJ` is logged to `console.error` and ignored.

**Via inputs on `<companion-agent-chat>`** (all read-only from the host's perspective, set once and templated in): `isDarkMode`, `isVoiceConversation`, `theme` ("light"/"dark"), `userName` (only affects the welcome greeting, "Hi, {userName}!" vs "Hello!").

**What you cannot control:**
- **The three welcome-screen prompt chips are a hardcoded module-scope constant, `OV`** (byte ~1169077): `[{title:"Ask about the conversation", subtitle:"Why can't the customer pay their bill?", icon:"s%chat"}, {title:"Search knowledge base or the web", subtitle:"What's our policy on reversing late fees?", icon:"s%search"}, {title:"Find a tool or workflow", subtitle:"Calculate customer's bill increase", icon:"s%build"}]`. There is no input, attribute, connector method, or event that reaches this array. It is assigned straight to `this.suggestions` in the component constructor.
- **Reading the compiled template further shows the chips have no click handler bound at all** (`wV`, the repeated-item template, has no `Hr("click", ...)` — only icon/title/subtitle bindings). As shipped, clicking a suggestion card does nothing; it is illustrative copy, not a functional shortcut into the composer.
- The composer's placeholder text ("Say something to your assistant"), the welcome subtitle ("How can I help you today?"), the Cancel tooltip ("Cancel agent query"), and the cancelled-message copy ("You stopped this response") are all hardcoded string literals on the component (`WE`, `prompt`, `TE`, `GU`) — no input overrides any of them.
- Voice input is entirely local: it wraps the browser's own `window.SpeechRecognition`/`webkitSpeechRecognition` (continuous mode, `en-US`, single alternative); there is no server round trip for transcription, and no way to swap the recognizer via inputs/attributes.

## Fully populated example

### ANALYZE_CONTENT round trip

```js
const bus = window._uiModuleEventTarget;
const conversationName = "projects/acme-payer-prod/locations/us/conversations/conv-9f21c8";
const nonce = crypto.randomUUID();

// 1. Agent types "Why was member M-4471982's pharmacy claim denied?" and hits Send.
bus.dispatchEvent(new CustomEvent("analyze-content-requested", {
  detail: {
    conversationName,
    conversationId: "conv-9f21c8",
    participantRole: "HUMAN_AGENT",
    nonce,
    request: {
      textInput: {
        companionQuery: "Why was member M-4471982's pharmacy claim denied?",
        text: null,
        enableSpellingCorrection: null,
        enableSplittingText: null,
        isAudioInput: null,
        languageCode: null,
      },
    },
  },
}));

// 2. ~1.4s later, the backend answers. The nonce above must match or this is dropped.
bus.dispatchEvent(new CustomEvent("analyze-content-response-received", {
  detail: {
    conversationName,
    payload: {
      nonce,
      response: {
        humanAgentSuggestionResults: [
          {
            generateCompanionSuggestionsResponse: {
              // REQUIRED non-empty or the whole suggestion is discarded (LV()/NV() gate):
              answerRecord: "projects/acme-payer-prod/locations/us/answerRecords/ar-7d0a41",
              suggestionIndex: 0,
              latestMessage: "projects/acme-payer-prod/locations/us/conversations/conv-9f21c8/messages/m-3391",
              companionSuggestion: {
                guidances: [],
                reactiveResponse: {
                  response:
                    "Claim CLM-88213004 for member M-4471982 was denied because the pharmacy " +
                    "benefit requires prior authorization for Ozempic (GLP-1 class) under the " +
                    "member's current plan, and no PA was on file at the time of fill. The " +
                    "member has also not yet met their $250 annual pharmacy deductible, so even " +
                    "an approved PA would apply the full negotiated rate ($412.18) toward the " +
                    "deductible rather than a copay. You can submit a retroactive PA request or " +
                    "direct the member to their prescriber's office to initiate one.",
                  toolCalls: [
                    {
                      toolCallInfo: {
                        tool: "projects/acme-payer-prod/locations/us/tools/pharmacy-claims-lookup",
                        toolDisplayName: "Pharmacy Claims Lookup",
                        toolDisplayDetails: "Looked up claim CLM-88213004 for member M-4471982",
                        action: "lookup_claim",
                        state: "TRIGGERED",
                        inputParameters: { memberId: "M-4471982", claimId: "CLM-88213004" },
                        createTime: "2026-09-02T18:04:11.203Z",
                      },
                    },
                  ],
                  groundingMetadata: {
                    webSearchQueries: [],
                    groundingChunks: [
                      {
                        retrievedContext: {
                          uri: "kb://plan-docs/PPO-Gold-2026/pharmacy-pa-list",
                          title: "PPO Gold 2026 — Pharmacy Prior Authorization List",
                          text: "GLP-1 agonists (including Ozempic, Wegovy) require prior authorization...",
                        },
                      },
                    ],
                    groundingSupports: [
                      {
                        segment: { startIndex: 41, endIndex: 149, text: "requires prior authorization for Ozempic (GLP-1 class) under the member's current plan" },
                        groundingChunkIndices: [0],
                      },
                    ],
                    searchEntryPoint: null,
                  },
                },
              },
            },
          },
        ],
        endUserSuggestionResults: [],
      },
    },
  },
}));
```

Resulting message-list rows (`vR()`), rendered in order:
```js
[
  { id: "<random-uuid>", qh: FK /* END_USER, right */, content: { text: ["Why was member M-4471982's pharmacy claim denied?"] }, bg: { loadingState: "LOADED" } },
  { id: "<random-uuid>", qh: GK /* HUMAN_AGENT, left */, content: { text: ["Claim CLM-88213004 for member M-4471982 was denied because..."] },
    bg: { groundingMetadata: {/* as above */}, toolId: "<resolved id if the tool run matches a known tool>" } },
]
```

### STREAMING round trip

```js
const bus = window._uiModuleEventTarget;
const conversationName = "projects/acme-payer-prod/locations/us/conversations/conv-9f21c8";
const streamId = "conv-9f21c8:streaming_reactive_companion_suggestions";
const nonce = crypto.randomUUID();

// 1. Agent submits "What's the member's remaining deductible before the specialty pharmacy benefit kicks in?"
bus.dispatchEvent(new CustomEvent("companion-reactive-stream-request", {
  detail: { streamId, conversationName, payload: { nonce, query: "What's the member's remaining deductible before the specialty pharmacy benefit kicks in?" } },
}));
// --> UI state for this row: Eq() === "AWAITING_FIRST_CHUNK" (no response.text yet)

// 2. First delta arrives.
bus.dispatchEvent(new CustomEvent("companion-reactive-stream-chunk-received", {
  detail: { streamId, conversationName, payload: { responseChunk: "Member M-4471982 has met $180.00 of their " } },
}));
// --> Eq() === "STREAMING" (response.text is now non-empty)

bus.dispatchEvent(new CustomEvent("companion-reactive-stream-chunk-received", {
  detail: { streamId, conversationName, payload: { responseChunk: "$250.00 annual pharmacy deductible ($70.00 remaining). " } },
}));

bus.dispatchEvent(new CustomEvent("companion-reactive-stream-chunk-received", {
  detail: { streamId, conversationName, payload: { responseChunk: "The specialty pharmacy benefit (30% coinsurance) applies once the deductible is met." } },
}));

// 3. Final chunk — server sends the authoritative full answer + grounding, and marks the turn done.
bus.dispatchEvent(new CustomEvent("companion-reactive-stream-chunk-received", {
  detail: {
    streamId, conversationName,
    payload: {
      isFinal: true,
      answerRecord: "projects/acme-payer-prod/locations/us/answerRecords/ar-a91f30",
      reactiveModeFinalResponse: {
        response:
          "Member M-4471982 has met $180.00 of their $250.00 annual pharmacy deductible " +
          "($70.00 remaining). Once met, the specialty pharmacy benefit applies at 30% " +
          "coinsurance for Tier 4 drugs.",
        groundingMetadata: {
          groundingChunks: [
            { retrievedContext: { uri: "kb://plan-docs/PPO-Gold-2026/deductible-summary", title: "PPO Gold 2026 — Deductible & Coinsurance Summary" } },
          ],
          groundingSupports: [
            { segment: { startIndex: 0, endIndex: 61, text: "Member M-4471982 has met $180.00 of their $250.00 annual pharmacy deductible" }, groundingChunkIndices: [0] },
          ],
          webSearchQueries: [],
          searchEntryPoint: null,
        },
      },
    },
  },
}));
// --> Eq() === "COMPLETED"; bubble text is REPLACED by reactiveModeFinalResponse.response, not appended.

// --- Cancellation, on a NEW query ---
const nonce2 = crypto.randomUUID();
bus.dispatchEvent(new CustomEvent("companion-reactive-stream-request", {
  detail: { streamId, conversationName, payload: { nonce: nonce2, query: "Summarize this member's entire claim history for the last 12 months" } },
}));
bus.dispatchEvent(new CustomEvent("companion-reactive-stream-chunk-received", {
  detail: { streamId, conversationName, payload: { responseChunk: "Pulling 12 months of claims for M-4471982..." } },
}));

// Agent clicks Cancel. HR()/IR() looks up the LAST pending nonce itself — it is nonce2 here.
bus.dispatchEvent(new CustomEvent("companion-reactive-stream-request", {
  detail: { streamId, conversationName, payload: { nonce: nonce2, cancellationTriggered: true } },
}));
// --> Eq() === "CANCELLATION_TRIGGERED" immediately (optimistic, no response.status yet).
// --> Further responseChunk/reactiveModeFinalResponse text for this nonce is now ignored by JK().

// Server confirms the abort with a terminal status chunk:
bus.dispatchEvent(new CustomEvent("companion-reactive-stream-chunk-received", {
  detail: { streamId, conversationName, payload: { isFinal: true, status: { code: 1, message: "Cancelled by client" } } },
}));
// --> Eq() === "CANCELLED"; bubble renders bg.nT === true -> "You stopped this response" (GU).
```

Underlying `gd` state for the two STREAMING rows above, after everything settles:
```js
[
  { request: { nonce, query: "What's the member's remaining deductible..." },
    response: { text: "Member M-4471982 has met $180.00 of their $250.00 annual pharmacy deductible ($70.00 remaining). Once met, the specialty pharmacy benefit applies at 30% coinsurance for Tier 4 drugs.",
                isFinal: true, answerRecord: "projects/.../answerRecords/ar-a91f30", groundingMetadata: {/*...*/} } },
  { request: { nonce: nonce2, query: "Summarize this member's entire claim history...", cancellationTriggered: true },
    response: { text: "Pulling 12 months of claims for M-4471982...", isFinal: true, status: { code: 1, message: "Cancelled by client" } } },
]
```

## Confidence

**VERIFIED** (matches the task's ground-truth facts, now additionally backed by exact code):
- Bus is `window._uiModuleEventTarget`.
- `analyze-content-response-received` shape and nonce-correlation/silent-drop behavior (traced to reducer `bX`, root element `aX`).
- Reactive answer path: `humanAgentSuggestionResults[].generateCompanionSuggestionsResponse.companionSuggestion.reactiveResponse.response`, gated on `generateCompanionSuggestionsResponse.answerRecord` being non-empty.
- `reactiveResponse` fields: `groundingMetadata`, `response`, `toolCalls` — confirmed as class `BN`'s exact `keys`/`L`/`A`.
- `reactive-api` attribute, default `"ANALYZE_CONTENT"`, alternative `"STREAMING"` — confirmed on root element class `aX`.
- ANALYZE_CONTENT composer request shape `{textInput:{companionQuery:<text>}}` — confirmed via class `PM`.
- STREAMING request/chunk shapes and every named field (`streamId`, `conversationName`, `payload.nonce/query/status/isFinal/reactiveModeFinalResponse`) — confirmed via both the dispatch site (`v1companion.js`) and the connector build site (`v1common.js`, byte 383829).
- Six state-machine names `AWAITING_FIRST_CHUNK / STREAMING / COMPLETED / CANCELLED / CANCELLATION_TRIGGERED / API_ERROR` — found verbatim as the literal return values of `Eq()`.
- `cancelReactiveQuery` as the Socket.IO wire field name, sent as `{}` when the DOM event carries `cancellationTriggered:true` — confirmed at `v1common.js` byte ~610477.
- Three prompt chips are the hardcoded constant `OV`, no input/attribute/connector path reaches them.

**READ FROM BUNDLE** (new findings from this pass, not previously asserted, each traceable to a specific function):
- Prompt-suggestion cards have **no click handler** in the compiled template (`wV`) — they render as inert copy, not clickable shortcuts. This may look surprising for a chat empty-state; it is exactly what the compiled Angular template contains, not an inference.
- Copy-to-clipboard (`Uc`, `generalConfig.clipboardMode==="EVENT_ONLY"` branch) is real and shared, but `companion-agent-chat`'s own `.da` component definition declares **no outputs** and its connector (`pV`) does not expose `Uc` — so the reactive answer bubble itself has no copy affordance in this build. The clipboard path is exercised by the Summary tab (`companion-agent-summary`'s `onCopy` → root `aX.Uc()`) and by tool/entity parameter "copy value" buttons (`companion-agent-tool`/`companion-agent-entity`, which inject the store directly and call `Uc()` without going through Outputs).
- `suggested-message-selected` is dispatched by a sibling next-best-action/workflow-suggestion widget's `dk()` call, not by `companion-agent-chat`'s own template — no call site of `.dk()` exists inside the chat component's render functions.
- `disabled-features="COMPANION_AGENT"` (one value of the `VJ` enum) is the mechanism to suppress the "Your assistant" tab from a host; full enum listed above.
- Message-item `id` is a **freshly regenerated random UUID** on every ANALYZE_CONTENT list recompute (not derived from the underlying nonce), while STREAMING ids are stable (`${nonce}-query` / `${nonce}-response`). No timestamp field exists on a message-item in either mode.
- Voice input is 100% client-side `window.SpeechRecognition`/`webkitSpeechRecognition` with no network round trip; the `<voice-input-button>` sub-component is purely presentational (emits `onToggleRecording`, does no recognition itself).
- `Fj` (the boolean gating whether Send is available / `UH()`'s "Send is not available at the moment" tooltip) is a writable signal defaulting to `true`; no code path that flips it to `false` was located in either bundle — its actual trigger (e.g. a missing generator config) is **INFERRED**, not confirmed.

**INFERRED** (plausible but not directly traced):
- The exact backend condition that produces a `dialogflow-api-error` with `source==="ANALYZE_CONTENT"` for a reactive query (vs. simply omitting `response`) was not observed as a concrete example in either bundle — only the reducer path that *handles* such an error was found.
- Whether a host application typically listens to `suggested-message-selected` / `copy-to-clipboard` at all (vs. these being unused hooks) could not be determined from these two bundles alone — that would require the surrounding host page, which is out of scope here.

## Files read

- `/private/tmp/claude-502/-Users-loso-mac-Projects/e8d62702-359c-4855-b866-eac970d322ba/scratchpad/v1companion.js` (`companion_agent.js`)
- `/private/tmp/claude-502/-Users-loso-mac-Projects/e8d62702-359c-4855-b866-eac970d322ba/scratchpad/v1common.js` (`common.js`)
