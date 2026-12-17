# Conversation Lifecycle & Participants

How a Dialogflow ES v2beta1 `Conversation` gets created (or found), how its `Participant`s get attached, how new `Message`s flow in and out, and how it gets torn down again — all mediated by custom events on `window._uiModuleEventTarget`. This covers the UI Module connector (`v1common.js`) and the parts of the Companion Agent element (`v1companion.js`) that track conversation/participant/message state. Suggestion content (Smart Reply, Knowledge Assist, Summarization payload internals) is out of scope except where a lifecycle event's shape requires it (e.g. `AnalyzeContentRequest`).

## Events

All events are `CustomEvent`s dispatched on `window._uiModuleEventTarget` via an internal `V(name, {detail}, uiModuleEventOptions)` / `dispatchAgentAssistEvent(name, {detail})` helper, and read via `ef(name, uiModuleEventOptions)` / `addAgentAssistEventListener(name, fn)` (Rx wrappers). "connector" = the code in `v1common.js` (`Sk`/`UiModulesConnector` classes). "module" = any subscriber — the container, individual feature modules, or the companion agent element.

| Event name | Direction | When it fires |
|---|---|---|
| `active-conversation-selected` | host → connector | Host/custom connector selects which conversation is "active." Connector effect `Ig` checks if `conversationName` is already in its store; if not, it auto-dispatches `conversation-initialization-requested` for it. |
| `conversation-initialization-requested` | host → connector (also connector → connector, self-fired) | Requests that the named conversation be initialized. Fired by hosts directly, by the `Ig` effect above, and by the event-based (Socket.IO) connector on receiving a `CONVERSATION_STARTED` lifecycle event. Handler `ag`: skips if conversation+both participants are already `LOADED`; otherwise `GET`s the conversation — 404 → create it (`Af`) + create `END_USER`/`HUMAN_AGENT` participants (`ee`); found → mark loaded, fire `existing-conversation-loaded`, then reconcile participants (`Nk`). |
| `conversation-initialized` | connector → module | Fired once **both** the conversation object and the `END_USER` and `HUMAN_AGENT` participant records are `LOADED` in the connector's store (guard function `Jc`, subscribed via a per-conversation "first time loaded" stream `store.Za`). Immediately after, the connector also fires `conversation-profile-requested` and flushes any `analyze-content-requested` call that arrived before initialization finished (queued per-conversation in `Wc`). **Verified live**: dispatching this detail directly makes a loading module render. |
| `existing-conversation-loaded` | connector → module | Fired only on the "found an existing conversation via GET during initialization" branch, distinct from (and prior to) `conversation-initialized`. |
| `conversation-started` | connector → module | Fired by the **event-based (Socket.IO) connector only**, when the notifier server pushes a `CONVERSATION_STARTED` lifecycle payload over the `conversation-lifecycle-event` socket channel. Always paired with an immediate `conversation-initialization-requested` for the same conversation. Not fired by the plain REST/API connector path. |
| `complete-conversation-requested` | host → connector | Requests the conversation be marked complete. Handler `wf`: calls `conversations.complete`, updates the store, then fires `conversation-completed`. |
| `conversation-completed` | connector → module | Fired after a successful `conversations.complete` call, **or** by the event-based connector when the notifier pushes `CONVERSATION_FINISHED` over `conversation-lifecycle-event`. |
| `get-conversation-requested` | host → connector | Ad-hoc `conversations.get` lookup, independent of the init/store flow (does not touch the connector's own state machine). |
| `get-conversation-response-received` | connector → module | Response to the above. |
| `conversation-profile-requested` | host → connector (also self-fired) | Requests `conversationProfiles.get`. Self-fired by the connector immediately after `conversation-initialized`, using `conversation.conversationProfile` as the profile name. |
| `conversation-profile-received` | connector → module | Response to the above; also stores the profile in the connector's per-conversation state. |
| `conversation-model-requested` | host → connector | Requests `conversationModels.get`. |
| `conversation-model-received` | connector → module | Response to the above. |
| `analyze-content-requested` | host → connector | Submits a new utterance (text/audio/event) from a given `participantRole` for the active conversation. Detail carries a `conversationId` (not a full conversation name) — the connector resolves it against `config.conversationProfileName`'s parent path. If the conversation isn't fully initialized yet, the request is queued (`Wc[conversationName]`) and replayed once `conversation-initialized` fires. Resolves the participant by role from the store's `participants` map, then calls `participants.analyzeContent`. |
| `analyze-content-response-received` | connector → module | Fired after a successful `analyzeContent` call, `detail.payload` = `{nonce, type, response, participant, request}`. |
| `analyze-content-received` | *documented, not found in either bundle* | Google's public docs (`custom-events.txt`) describe this as dispatchable by a connector/host to hand a `AnalyzeContentRequest` for a `HUMAN_AGENT`/`END_USER` message to the modules, with an example payload `{participantRole, request:{textInput:{text}, messageSendTime}}`. The literal string does not appear anywhere in `v1common.js` or `v1companion.js`; the event this codebase actually fires after an analyze-content round trip is `analyze-content-response-received`. Flagged, not invented. |
| `new-message-received` | connector → module | Event-based (Socket.IO) connector only: fires when the notifier pushes a `NEW_MESSAGE` payload over the `new-message-event` socket channel. `detail` = the raw `Message` object (`newMessagePayload`). The companion agent's own listener ignores messages whose `companionQuery` flag is true. |
| `new-message-event` | *transport-level, not a DOM event* | The underlying Socket.IO channel name the event-based connector listens on (`a.socket.on("new-message-event", a.ng)`), translated into the DOM `new-message-received` custom event. Not dispatched on `_uiModuleEventTarget` itself. |
| `new-recognition-result-notification-event` | *transport-level, not a DOM event* | Socket.IO channel for streaming ASR partials (voice channel only). Translated into a DOM event named **`new-recognition-result-received`** (not the same string as the socket channel) with `detail:{recognitionResult, publishTime, messageName, participantRole}`. |
| `conversation-lifecycle-event` | *transport-level, not a DOM event* | Socket.IO channel carrying `{type: "CONVERSATION_STARTED" \| "CONVERSATION_FINISHED" \| "HUMAN_INTERVENTION_NEEDED", conversation}`, fanned out by the connector into `conversation-started`+`conversation-initialization-requested`, `conversation-completed`, or `human-agent-transfer-initiated` respectively. |
| `human-agent-transfer-initiated` | connector → module | Fired when the event-based connector sees `HUMAN_INTERVENTION_NEEDED` on the lifecycle channel. `detail:{conversationName}`. |
| `dark-mode-toggled` | host → connector/module (documented only) | Per Google's docs, a custom connector must dispatch this when the host app's theme changes, `detail:{on: boolean}`. String not found in `v1common.js` or `v1companion.js` — handled inside the container/individual module rendering code (a separate, larger bundle not covered here), not the connector or companion element. |
| "conversation not started" | *internal UI state, not an event* | `v1companion.js` computes an internal view-state literal `"CONVERSATION_NOT_STARTED"` inside the summarization panel's view-model (alongside `NO_SUMMARIES`, `GENERATING_SUMMARY`, `SUMMARY_DETAILS`, `SUMMARY_HISTORY_LIST`) purely to decide which placeholder text to render. It is derived from whether any messages/summaries exist yet, not from `conversation.lifecycleState`, and is never dispatched as a custom event. |

## Shapes

### Conversation

The connector never destructures this object by field name for its own control flow beyond `.name` and `.conversationProfile` — it is otherwise passed through opaquely from the Dialogflow ES v2beta1 REST response. Field list below is therefore only partially bundle-verified; see Confidence.

| Field | Type | Notes |
|---|---|---|
| `name` | scalar (string) | `projects/{p}/locations/{l}/conversations/{id}`. Read directly by the connector to key its store and to build participant/message paths. **Bundle-verified.** |
| `conversationProfile` | scalar (string) | Resource name of the `ConversationProfile`. Read directly by the connector to fire `conversation-profile-requested` right after init. **Bundle-verified.** |
| `lifecycleState` | enum `LifecycleState` | `LIFECYCLE_STATE_UNSPECIFIED \| IN_PROGRESS \| COMPLETED`. **Verified live** (established fact) — not found as a literal string in either bundle because the connector never reads it itself. |
| `conversationStage` | enum `ConversationStage` | `CONVERSATION_STAGE_UNSPECIFIED \| VIRTUAL_AGENT_STAGE \| HUMAN_ASSIST_STAGE`. **Verified live** — same caveat as above. |
| `startTime` | scalar (RFC3339 timestamp) | Not observed in bundle; standard Dialogflow ES v2beta1 field. **Inferred.** |
| `endTime` | scalar (RFC3339 timestamp) | Set once complete. **Inferred.** |
| `conversationStats` | message | Turn counts, etc. **Inferred**, not touched by these bundles. |

### Participant

Same caveat as Conversation — mostly an opaque pass-through. What *is* bundle-verified is how the connector creates/patches them and the two enums involved.

| Field | Type | Notes |
|---|---|---|
| `name` | scalar (string) | `.../conversations/{id}/participants/{id}`. Used directly to call `participants.analyzeContent` and `participants.patch`. **Bundle-verified.** |
| `role` | enum `ParticipantRole` | `ROLE_UNSPECIFIED \| HUMAN_AGENT \| AUTOMATED_AGENT \| END_USER`. Full enum found verbatim in `v1companion.js` (object `BL`). The connector only ever *creates* `END_USER` and `HUMAN_AGENT` participants itself (array `Ce = ["END_USER","HUMAN_AGENT"]`); it never creates an `AUTOMATED_AGENT` participant. **Bundle-verified.** |
| `agentDesktopSource` | enum `AgentDesktopSource` | `AGENT_DESKTOP_SOURCE_UNSPECIFIED \| LIVE_PERSON \| GENESYS_CLOUD \| TWILIO \| SALESFORCE \| ZENDESK \| NICE_CX_ONE \| AWS_CONNECT \| OTHER \| FIVE9`. Full enum found verbatim in `v1common.js`. Derived from the connector's `agentDesktop` / `agentDesktopSource` config (helper `Jk`); set on `participants.create` and separately PATCHed (`updateMask=agentDesktopSource`) onto the `HUMAN_AGENT` participant once the desktop identity is known. **Bundle-verified.** |
| `obfuscatedExternalUserId` | scalar (string) | Not observed as a `Participant` field in these bundles — it appears instead on `AnalyzeContentRequest` (see below). Standard Dialogflow ES v2beta1 `Participant` field. **Inferred** (real field exists on the API, but the bundle evidence for the string comes from a different message). |
| `documentsMetadataFilters` | message | Same caveat — observed on `CompanionQueryParams`, not on `Participant`, in these bundles. **Inferred.** |
| `sipRecordingMediaLabel` | scalar (string) | Not observed anywhere in either bundle. **Inferred** from general Dialogflow ES v2beta1 knowledge. |

### `ParticipantsMap` (as carried on `conversation-initialized`)

```ts
type ParticipantsMap = {
  END_USER?: Participant;
  HUMAN_AGENT?: Participant;
  // AUTOMATED_AGENT is a valid Participant.role value but the connector
  // never populates this key itself.
};
```
Bundle-verified: built by keying an object on `participant.role` (`Lk`: `participants: {...prev, [b.role]: b}`).

### Message

**This is the one full protobuf-style class found in the bundle** (`v1companion.js`, class `VM`, decoded via its `.l()` field-metadata method — `L` = repeated<message>, `A` = singular message, `ea` = enum, unlisted = scalar):

| Field | Type | Notes |
|---|---|---|
| `name` | scalar | Message resource name, `.../messages/{id}`. |
| `content` | scalar | The message text. |
| `languageCode` | scalar | BCP-47 code, e.g. `"en-US"`. |
| `participant` | scalar | Participant **resource name** (string), not an embedded `Participant` object. |
| `participantRole` | enum `ParticipantRole` (`ea` field, class `BL`) | `ROLE_UNSPECIFIED \| HUMAN_AGENT \| AUTOMATED_AGENT \| END_USER`. |
| `createTime` | scalar | RFC3339 timestamp. Defaulted client-side to `new Date().toISOString()` if the API omits it on an `AnalyzeContentResponse.message` (seen in `v1companion.js`'s `analyze-content-response-received` handler). |
| `sendTime` | scalar | RFC3339 timestamp, client-declared send time (as opposed to server-recorded `createTime`). |
| `companionQuery` | scalar (boolean) | Flags a message that was synthetically generated by/for the companion agent's own querying, so the companion's `new-message-received` listener explicitly skips these (`d.companionQuery \|\| ...`). |
| `responseMessages` | repeated<`ResponseMessage`> (class `cN`) | Structured reply content — out of scope here (suggestion-content domain). Sub-fields found: `text`, `payload`, `liveAgentHandoff`, `endInteraction`, `mixedAudio`, `telephonyTransferCall`, `dtmf`. |
| `messageAnnotation` | message<`MessageAnnotation`> (class `HP`) | `{containEntities: scalar, parts: repeated<AnnotatedMessagePart>}`; `AnnotatedMessagePart` = `{text, entityType, formattedValue}`. |
| `sentimentAnalysis` | message<`SentimentAnalysisResult`> (class `KP`) | `{queryTextSentiment: Sentiment, conversationTextSentiment: Sentiment, status: google.rpc.Status}`; `Sentiment` = `{score, magnitude}`. |
| `speechToTextInfo` | message<`SpeechToTextInfo`> (class `MM`) | `{streamStartTime, utteranceStartOffset, utteranceEndOffset, confidence, isInputText: scalars; speechWordInfo: repeated<SpeechWordInfo>{word,startOffset,endOffset,confidence}; recordedAudioGcsUri: message{uri}}`. |
| `automatedAgentParameters` | scalar/struct (no message class; flagged non-repeated in field metadata) | Dynamic JSON (`google.protobuf.Struct`-shaped), not a fixed jspb class. |
| `webhookPayloads` | scalar/struct, **repeated** (field metadata flags it repeated even without an `L` entry, since Struct has no fixed shape) | Array of dynamic JSON blobs. |
| `cxCurrentPage` | scalar | CX current-page resource name, present when the conversation is CX-agent-backed. |

### `AnalyzeContentRequest` (the `request` field of `analyze-content-requested` / `AnalyzeContentRequestDetails`)

Also found as a full class (`v1companion.js`, `DM`):

| Field | Type |
|---|---|
| `text` | scalar |
| `textInput` | message `TextInput` (`PM`): `{text, companionQuery, languageCode, enableSpellingCorrection, enableSplittingText, isAudioInput}` |
| `audio` / `audioInput` | message (`FM` / `GM`) — voice channel |
| `eventInput` | message `EventInput` (`IM`): `{name, parameters, languageCode}` |
| `intentInput` | message (`JM`) |
| `suggestionInput` | message (`NM`) |
| `companionSuggestionInput` | message (`HM`) |
| `replyAudioConfig` | message (`LM`) |
| `queryParams` / `assistQueryParams` | message (`KM` / `EM`, the latter = `CompanionQueryParams`: `{documentsMetadataFilters, isReactiveQuery}`) |
| `speechToTextInfo` | message (`MM`, same class as `Message.speechToTextInfo`) |
| `toolResponses` | message (`QM`) |
| `cxParameters` | scalar/struct (dynamic JSON, no fixed class) |
| `cxParameterScope` | scalar |
| `cxCurrentPage` | scalar |
| `messageSendTime` | scalar (timestamp) |
| `requestId` | scalar |
| `obfuscatedExternalUserId` | scalar |

### `AnalyzeContentRequestDetails` (the actual `analyze-content-requested` event detail — per Google's public docs, matches bundle usage)

```ts
interface AnalyzeContentRequestDetails {
  type?: string;
  conversationId: string;          // NOT a full conversation name — see connector notes below
  participantRole: "ROLE_UNSPECIFIED" | "HUMAN_AGENT" | "AUTOMATED_AGENT" | "END_USER";
  request: AnalyzeContentRequest;
}
```
Bundle-verified nuance: the connector rebuilds the full `conversationName` itself as `{conversationProfileParentPath}/conversations/{conversationId}` — it does not accept a pre-built conversation name here, unlike almost every other lifecycle event.

### `DialogflowApiErrorPayload.source` enum values relevant to this domain (from `ui-modules-events-documentation.html` / `events.txt`)

`INITIALIZATION`, `AUTHORIZATION`, `ANALYZE_CONTENT`, `LIST_MESSAGES`, `BATCH_CREATE_MESSAGES`, `GET_CONVERSATION`, `GET_CONVERSATION_PROFILE`, `GET_CONVERSATION_MODEL`, `COMPLETE_CONVERSATION` — all confirmed as the literal `source` strings the connector sets in `setError(...)` calls throughout the lifecycle effects above (`v1common.js`).

## What you can push

A host app (or custom connector) can:
- **Select which conversation is active**: `active-conversation-selected` with `{conversationName}`. If unseen, this auto-triggers full initialization.
- **Force (re-)initialization**: `conversation-initialization-requested` with `{conversationName}`. Safe to fire repeatedly — it no-ops once conversation + both participants are `LOADED`.
- **Ask for a specific-ID conversation to be created**, by passing a `conversationName` whose trailing segment is a real ID the host wants to reuse; the connector extracts that ID and passes it as `conversationId` on `conversations.create` if the `GET` 404s.
- **Feed new utterances**: `analyze-content-requested` with `{conversationId, participantRole, request}` — text, audio, or event input, for `HUMAN_AGENT` or `END_USER` (or any role that actually has a `Participant` in the store — if the role key is missing the request silently resolves to nothing, per `y?...:Qc()`).
- **Mark the conversation done**: `complete-conversation-requested` with `{conversationName}`.
- **Directly pull conversation/profile/model data on demand**: `get-conversation-requested`, `conversation-profile-requested`, `conversation-model-requested`.
- **List or seed transcript history**: `list-messages-requested`, `batch-create-messages-requested` (the latter explicitly does *not* trigger Agent Assist suggestion generation, per Google's docs — it's a pure transcript-seeding path).
- **Toggle dark mode notification**: `dark-mode-toggled` (per Google's docs; consumed outside these two bundles).

A host app **cannot**, from these two bundles:
- Directly set `lifecycleState` or `conversationStage` on an existing conversation — there is no `conversations.patch` call wired to any custom event in `v1common.js` (only `conversationProfiles.patch` and `participants.patch` are reachable from events; `conversations.patch` exists on the REST client class `ne` but nothing in the traced event wiring calls it).
- Create an `AUTOMATED_AGENT` participant through the normal init flow — the connector's own reconciliation loop only ever creates `END_USER`/`HUMAN_AGENT`.
- Change which roles the connector auto-manages (`Ce = ["END_USER","HUMAN_AGENT"]` is a hardcoded array, not a config option).
- Get a guaranteed *synchronous* `analyze-content-response-received` for an `analyze-content-requested` fired before init finishes — it is silently queued (one pending request per conversation, last one wins — `Wc[conversationName]` is a single slot, not a list) and replayed once `conversation-initialized` fires.

## Fully populated example

Healthcare-payer chat scenario: a member is disputing a denied MRI claim; the CSR is mid-conversation. This is what a host/custom connector would dispatch to drive the module through a full lifecycle, with every field populated.

```js
// 1. Host selects the conversation (usually the very first event fired).
dispatchAgentAssistEvent('active-conversation-selected', {
  detail: {
    conversationName: 'projects/optum-payer-prod/locations/us-central1/conversations/conv-8f21c9a0-mbr-90210'
  }
});

// 2. (Internally auto-fired by the connector's `Ig` effect, or dispatch it yourself)
dispatchAgentAssistEvent('conversation-initialization-requested', {
  detail: {
    conversationName: 'projects/optum-payer-prod/locations/us-central1/conversations/conv-8f21c9a0-mbr-90210'
  }
});

// 3a. If the conversation already existed (GET succeeded), the connector fires this
//     BEFORE conversation-initialized:
dispatchAgentAssistEvent('existing-conversation-loaded', {
  detail: {
    conversationName: 'projects/optum-payer-prod/locations/us-central1/conversations/conv-8f21c9a0-mbr-90210',
    payload: {
      conversation: {
        name: 'projects/optum-payer-prod/locations/us-central1/conversations/conv-8f21c9a0-mbr-90210',
        lifecycleState: 'IN_PROGRESS',
        conversationStage: 'HUMAN_ASSIST_STAGE',
        conversationProfile: 'projects/optum-payer-prod/locations/us-central1/conversationProfiles/cp-member-svc-chat',
        startTime: '2026-09-02T14:03:11.482Z'
      }
    }
  }
});

// 3b. Fully populated `conversation-initialized` — the event that actually
//     unblocks a spinning module. Every field a host is known to be able to
//     populate is filled in.
dispatchAgentAssistEvent('conversation-initialized', {
  detail: {
    conversation: {
      name: 'projects/optum-payer-prod/locations/us-central1/conversations/conv-8f21c9a0-mbr-90210',
      lifecycleState: 'IN_PROGRESS',
      conversationStage: 'HUMAN_ASSIST_STAGE',
      conversationProfile: 'projects/optum-payer-prod/locations/us-central1/conversationProfiles/cp-member-svc-chat',
      startTime: '2026-09-02T14:03:11.482Z',
      endTime: null
    },
    participants: {
      END_USER: {
        name: 'projects/optum-payer-prod/locations/us-central1/conversations/conv-8f21c9a0-mbr-90210/participants/part-end-user-4471',
        role: 'END_USER'
      },
      HUMAN_AGENT: {
        name: 'projects/optum-payer-prod/locations/us-central1/conversations/conv-8f21c9a0-mbr-90210/participants/part-human-agent-7723',
        role: 'HUMAN_AGENT',
        agentDesktopSource: 'GENESYS_CLOUD'
      }
    }
  }
});

// 4. The member types their message — host reports it via analyzeContent.
dispatchAgentAssistEvent('analyze-content-requested', {
  detail: {
    type: 'END_USER_MESSAGE',
    conversationId: 'conv-8f21c9a0-mbr-90210',
    participantRole: 'END_USER',
    request: {
      textInput: {
        text: "Hi, I'm calling about claim CLM-2026-0091834 for my MRI at Providence St. Vincent on 8/14. It says denied but I have a referral on file.",
        languageCode: 'en-US',
        companionQuery: false,
        enableSpellingCorrection: true,
        enableSplittingText: true,
        isAudioInput: false
      },
      messageSendTime: '2026-09-02T14:05:02.113Z',
      requestId: 'req-a1c9-0091',
      obfuscatedExternalUserId: 'mbr-90210-obf-6e2f1a'
    }
  }
});

// 5. The connector reports the raw AnalyzeContentResponse (a full Message
//    with every documented field populated, including the nested proto
//    sub-objects reverse-engineered from v1companion.js).
dispatchAgentAssistEvent('analyze-content-response-received', {
  detail: {
    conversationName: 'projects/optum-payer-prod/locations/us-central1/conversations/conv-8f21c9a0-mbr-90210',
    payload: {
      nonce: 'nonce-38f0a2',
      type: 'END_USER_MESSAGE',
      participant: {
        name: 'projects/optum-payer-prod/locations/us-central1/conversations/conv-8f21c9a0-mbr-90210/participants/part-end-user-4471',
        role: 'END_USER'
      },
      request: { /* same AnalyzeContentRequest as step 4 */ },
      response: {
        message: {
          name: 'projects/optum-payer-prod/locations/us-central1/conversations/conv-8f21c9a0-mbr-90210/messages/msg-000412',
          content: "Hi, I'm calling about claim CLM-2026-0091834 for my MRI at Providence St. Vincent on 8/14. It says denied but I have a referral on file.",
          languageCode: 'en-US',
          participant: 'projects/optum-payer-prod/locations/us-central1/conversations/conv-8f21c9a0-mbr-90210/participants/part-end-user-4471',
          participantRole: 'END_USER',
          createTime: '2026-09-02T14:05:02.900Z',
          sendTime: '2026-09-02T14:05:02.113Z',
          companionQuery: false,
          cxCurrentPage: null,
          messageAnnotation: {
            containEntities: true,
            parts: [
              { text: 'CLM-2026-0091834', entityType: 'claim_number', formattedValue: 'CLM-2026-0091834' },
              { text: 'Providence St. Vincent', entityType: 'facility_name', formattedValue: 'Providence St. Vincent Medical Center' },
              { text: '8/14', entityType: 'date', formattedValue: '2026-08-14' }
            ]
          },
          sentimentAnalysis: {
            queryTextSentiment: { score: -0.2, magnitude: 0.4 },
            conversationTextSentiment: { score: -0.1, magnitude: 0.6 },
            status: { code: 0, message: '', details: [] }
          },
          speechToTextInfo: null,
          automatedAgentParameters: null,
          webhookPayloads: [],
          responseMessages: []
        }
      }
    }
  }
});

// 6. Backfilling prior transcript lines without triggering suggestions
//    (e.g. loading chat history from the agent desktop on handoff).
dispatchAgentAssistEvent('batch-create-messages-requested', {
  detail: {
    conversationName: 'projects/optum-payer-prod/locations/us-central1/conversations/conv-8f21c9a0-mbr-90210',
    request: {
      requests: [
        {
          parent: 'projects/optum-payer-prod/locations/us-central1/conversations/conv-8f21c9a0-mbr-90210',
          message: {
            content: 'Thanks for calling Optum Member Services, this is Dana — how can I help today?',
            participantRole: 'HUMAN_AGENT',
            languageCode: 'en-US',
            sendTime: '2026-09-02T14:04:40.000Z'
          }
        }
      ]
    }
  }
});

// 7. Member's deductible/claim context is resolved server-side by the CSR
//    tooling; agent marks the dispute handled and completes the conversation.
dispatchAgentAssistEvent('complete-conversation-requested', {
  detail: {
    conversationName: 'projects/optum-payer-prod/locations/us-central1/conversations/conv-8f21c9a0-mbr-90210'
  }
});

// 8. Connector confirms completion on the backend.
dispatchAgentAssistEvent('conversation-completed', {
  detail: {
    conversationName: 'projects/optum-payer-prod/locations/us-central1/conversations/conv-8f21c9a0-mbr-90210'
  }
});
```

Supporting plausible member/claim context referenced in the example above (not part of any UIM event shape — shown for scenario realism only): member ID `MBR-90210-4471`, plan `Optum Gold PPO 2500`, claim `CLM-2026-0091834`, provider `Providence St. Vincent Medical Center`, service `MRI Lumbar Spine w/o Contrast (CPT 72148)`, denial reason `Missing prior authorization`, YTD deductible `$1,840.00 of $2,500.00 met`, pharmacy benefit manager `OptumRx`, member phone last-4 `4471`.

## Confidence

**VERIFIED** (given as ground truth / confirmed live by the parent task, not re-derived here):
- Event bus is `window._uiModuleEventTarget` (an `HTMLDivElement`), not `document`/`window`.
- `conversation-initialized` detail shape is `{conversation, participants}`, `participants` keyed by role (`END_USER`, `HUMAN_AGENT`).
- Dispatching that detail directly unblocks a spinning module.
- Until `conversation-initialized` fires, a module only shows an invisible `mat-spinner` labeled "Loading conversation."
- `Conversation.lifecycleState` and `Conversation.conversationStage` accept at least `IN_PROGRESS` and `HUMAN_ASSIST_STAGE` respectively (confirmed working live) — neither field's literal name appears in `v1common.js` or `v1companion.js` because neither bundle ever reads those two fields itself.
- The companion element subscribes to `conversation-initialized`, `analyze-content-requested`, and `new-message-received`.

**READ FROM BUNDLE** (traced directly in `v1common.js` and/or `v1companion.js`, minified identifiers noted parenthetically as breadcrumbs, not as an API):
- Full REST call map: `conversations.create/get/complete/list/patch`, `participants.create/batchCreate/get/list/patch/analyzeContent`, `messages.batchCreate/list`, `conversationProfiles.get/create/delete/list/patch`, `conversationModels.create/delete` (classes `ne`, `pe`, `oe`, `me`, `le` in `v1common.js`).
- The full initialization/reconciliation state machine: `active-conversation-selected` → (`Ig`) → `conversation-initialization-requested` → (`ag`) → GET → 404 branch creates conversation (`Af`) + iterates `Ce=["END_USER","HUMAN_AGENT"]` creating participants (`ee`); found branch fires `existing-conversation-loaded` then reconciles participants via `participants.list` (`Nk`), patching `agentDesktopSource` onto an existing `HUMAN_AGENT` if missing (`Xg`).
- `conversation-initialized` firing condition: conversation state and both `END_USER`/`HUMAN_AGENT` participant states must all read `"LOADED"` (guard `Jc`); immediately followed by a self-fired `conversation-profile-requested`; a single queued `analyze-content-requested` per conversation (`Wc`) is flushed at this point.
- `ParticipantRole` enum verbatim: `ROLE_UNSPECIFIED, HUMAN_AGENT, AUTOMATED_AGENT, END_USER` (object `BL`, `v1companion.js`).
- `AgentDesktopSource` enum verbatim: `AGENT_DESKTOP_SOURCE_UNSPECIFIED, LIVE_PERSON, GENESYS_CLOUD, TWILIO, SALESFORCE, ZENDESK, NICE_CX_ONE, AWS_CONNECT, OTHER, FIVE9` (object `ie`, `v1common.js`), and its derivation from the connector's `agentDesktop`/`agentDesktopSource` config (`Jk`).
- The full `Message` proto shape (class `VM`, `v1companion.js`) including which fields are repeated-message, singular-message, enum, or scalar, per its `.l()` metadata.
- The full `AnalyzeContentRequest` shape (class `DM`) and its `TextInput` (`PM`) / `EventInput` (`IM`) sub-shapes.
- The event-based (Socket.IO) connector's channel-to-DOM-event translation: `conversation-lifecycle-event` → `conversation-started`/`conversation-completed`/`human-agent-transfer-initiated`; `new-message-event` → `new-message-received`; `new-recognition-result-notification-event` → `new-recognition-result-received`.
- `DialogflowApiErrorPayload.source` literal values used across every lifecycle effect (`INITIALIZATION`, `AUTHORIZATION`, `ANALYZE_CONTENT`, `LIST_MESSAGES`, `BATCH_CREATE_MESSAGES`, `GET_CONVERSATION`, `GET_CONVERSATION_PROFILE`, `GET_CONVERSATION_MODEL`, `COMPLETE_CONVERSATION`).
- The companion element's own per-conversation state shape defaults to `{hj:[], Bp:{}, conversation:null, Xp:false, ck:[]}` — `hj` = pending/loaded analyze-content entries, `ck` = pending/loaded summarization entries, `Xp` = "unread new message" flag, `conversation` = last `conversation-initialized` payload's conversation object.
- `analyze-content-received` (a named event in Google's public `custom-events.txt` doc) does **not** appear as a literal string in either bundle.
- `dark-mode-toggled` and the internal `"CONVERSATION_NOT_STARTED"` view-state string do not appear as literal strings tied to the event bus in either bundle (the latter is a UI view-state computed property, not an event, and is clearly present as a string — just not as a dispatched event).

**INFERRED** (not found literally in either bundle; based on the established facts, the linked Dialogflow ES v2beta1 REST reference conventions, or general product knowledge — flagged, not asserted as bundle fact):
- Full `LifecycleState` enum (`LIFECYCLE_STATE_UNSPECIFIED, IN_PROGRESS, COMPLETED`) and full `ConversationStage` enum (`CONVERSATION_STAGE_UNSPECIFIED, VIRTUAL_AGENT_STAGE, HUMAN_ASSIST_STAGE`) beyond the two values verified live.
- `Conversation.startTime`, `Conversation.endTime`, `Conversation.conversationStats` — standard Dialogflow ES v2beta1 fields, not touched by either bundle.
- `Participant.obfuscatedExternalUserId`, `Participant.documentsMetadataFilters`, `Participant.sipRecordingMediaLabel` — real Dialogflow ES v2beta1 `Participant` fields per general API knowledge; the bundle only shows the first two field *names* on unrelated classes (`AnalyzeContentRequest`, `CompanionQueryParams`), not on `Participant` itself, and the third wasn't found anywhere.
- Whether `conversations.patch` (present on the REST client class `ne` but not wired to any custom event found) is reachable through some other, undiscovered event or host-only code path.
- All healthcare-payer scenario content in the "Fully populated example" (member ID, claim number, provider, denial reason, deductible figures) — fabricated for illustration, not sourced from either bundle.
