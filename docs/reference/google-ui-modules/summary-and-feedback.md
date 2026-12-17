# Conversation summarization, answer records, and the Settings tab

Reverse-engineered from `v1common.js` (the connector, ~392KB) and `v1companion.js` (the Companion Agent element, ~1.26MB). Covers the `conversation-summarization-*` and `patch-answer-record-*` / `answer-record-*` event pairs end to end — request/response wire shapes, the `AnswerRecord`/`AnswerFeedback` proto tree, what `companion-agent-summary` renders and how it drives feedback, what the Settings tab (`companion-agent-runtime-settings`) actually exposes, and the full `disabled-features` enum. Minified identifiers are given as parenthetical breadcrumbs (e.g. "`nd` on `re`, v1common.js") so a reader can find the exact line again — they are not part of any public API.

## Events

| Event | Direction | When it fires |
|---|---|---|
| `conversation-summarization-requested` | Module → Connector | Dispatched by the module to ask for a conversation summary. Two producers exist in these bundles: (1) `companion-agent-summary`'s "Generate" / refresh button (`rV`, v1companion.js) — always omits `request`; (2) the connector itself, auto-dispatching the *same* event onto the bus right before it processes a `handoff-requested` action, this time *with* a `request` body, gated on the conversation already having ≥1 message (`Rk`, v1common.js: `conversationsApi.messagesApi.list(conversationName,{pageSize:1})`). |
| `conversation-summarization-received` | Connector → Module | The `suggestConversationSummary` REST call (`nd` on `re`, v1common.js → `dialogflow.projects.locations.conversations.suggestions.suggestConversationSummary`) resolved. |
| `patch-answer-record-requested` | Module → Connector | Module asks to PATCH an `AnswerRecord` — used for the summary panel's inline "Edit → Save" flow (`mW`, v1companion.js), and (outside this domain but same wire shape) for smart-reply click feedback (`ef("smart-reply-selected")`, v1common.js) and the "Undo" action of the post-feedback snackbar. |
| `patch-answer-record-received` | Connector → Module | The `answerRecords.patch` REST call (`Na` on `je`, v1common.js → `dialogflow.projects.locations.answerRecords.patch`) resolved; carries the full post-patch `AnswerRecord`. |
| `answer-record-requested` | Module → Connector | Module asks to fetch one `AnswerRecord` by name. No dispatch site for this event exists in either bundle (only the `ef("answer-record-requested")` subscribe/handler side, `Lf` on `Sk`) — the producer lives in a module bundle not supplied for this analysis. |
| `answer-record-received` | Connector → Module | The `answerRecords.get` REST call (`get` on `je`) resolved. |
| `dialogflow-api-error` | Connector → Module | Fired instead of the `-received` event on failure, for *any* Dialogflow call. Filtered by `.source`: `"CONVERSATION_SUMMARIZATION"` for a failed summary, `"PATCH_ANSWER_RECORD"` for a failed patch, and (this looks like an unfixed placeholder in Google's own code, not a documented value) `"TYPE_UNSPECIFIED"` for a failed answer-record fetch. |
| `snackbar-notification-requested` | Connector → Module (host-observable) | Fired by the connector immediately after a **thumbs-down** patch succeeds (`correctnessLevel !== "NOT_CORRECT"` is false and `suppressUndoSnackbar` is falsy) — offers an "Undo" action that re-dispatches `patch-answer-record-requested` with `correctnessLevel: "CORRECTNESS_LEVEL_UNSPECIFIED"`. Generic event shared by other features too. |

### `conversation-summarization-requested` detail

```ts
{
  conversationName?: string;   // e.g. "projects/p/locations/l/conversations/c"; if omitted the
                                // connector falls back to whatever conversation is "active" in its
                                // own store (`fe(f)` combineLatest pairing, `nd` effect, v1common.js)
  nonce?: string;               // correlation id; the module's own "Generate" button always sets one
                                // via a UUID helper ($J, v1companion.js: crypto.randomUUID() or a
                                // fallback RNG)
  request?: SuggestConversationSummaryRequest;  // see Shapes — passed through to the REST body
                                                 // verbatim ("m||{}"); the manual Generate button
                                                 // NEVER sets this field (only nonce+conversationName)
}
```

### `conversation-summarization-received` detail

```ts
{
  conversationName: string;
  nonce?: string;                          // echoes the request's nonce
  response: SuggestConversationSummaryResponse;   // see Shapes
}
```

### `patch-answer-record-requested` detail

```ts
{
  payload: {
    conversationName: string;
    answerRecord: AnswerRecord;             // partial — only the fields named by updateMask matter
    previousAnswerRecord?: AnswerRecord;    // optional; if present, becomes the body of the
                                             // auto-generated "Undo" action instead of the connector's
                                             // own default-unspecified fallback
    suppressUndoSnackbar?: boolean;         // true = never show the post-feedback "Undo" snackbar
  };
  options: {
    updateMask: string;                     // FieldMask as a comma/dot path string — becomes the
                                             // `updateMask` query param on the PATCH call
  };
}
```

Both `answerRecord.name` and `previousAnswerRecord.name` are run through a name-normalizer (`Ef`, referenced in v1common.js's `xg` effect but its own definition wasn't located in either bundle) before the call.

### `patch-answer-record-received` detail

```ts
{
  conversationName: string;
  payload: AnswerRecord;   // the FULL AnswerRecord resource, post-patch (the PATCH response body)
}
```

### `answer-record-requested` detail

```ts
{
  answerRecordName: string;   // "projects/*/locations/*/answerRecords/*"
}
```
`conversationName` for the matching `-received` event is **not** read back from this detail — the handler (`Lf` on `Sk`, v1common.js) pairs the request with the connector's own "active conversation" observable (`fe(f)`) to fill it in. (READ FROM BUNDLE with moderate confidence — `f` is a shared identifier reused across several effects in the same closure and its exact source wasn't independently confirmed.)

### `answer-record-received` detail

```ts
{
  conversationName: string;
  payload: AnswerRecord;
}
```

## Shapes

Decoder key: `keys` = every field on the class; `A:` = singular embedded message; `L:` = repeated message; `ea:` = enum-typed field (maps field name → the enum object); `ta:` = a `map<string,string>`-shaped field (structural marker, no value class). Scalars are anything in `keys` with no `A`/`L`/`ea`/`ta` entry.

### `SuggestConversationSummaryRequest`
Not a generated class in either bundle — the module never validates or types the object it puts in `request`; it is forwarded to the REST body as-is. Field names below are inferred from the response's echo fields (`lQ`) and Dialogflow ES v2beta1's public `suggestConversationSummary` REST surface (INFERRED, not read from a bundle class):

| Field | Type | Drives |
|---|---|---|
| `contextSize` | scalar (int32) | Max number of most-recent messages the model may use. |
| `latestMessage` | scalar (string, message resource name) | Summarize only up through this message. |

### `SuggestConversationSummaryResponse` (`lQ`, v1companion.js)
| Field | Type | Drives |
|---|---|---|
| `summary` | message\<`kQ`\> | The actual summarization suggestion — see below. |
| `latestMessage` | scalar (string) | Echoes the request's `latestMessage` (or the message actually used). |
| `contextSize` | scalar (int32) | Echoes the request's `contextSize` (or the size actually used). |

### `ConversationSummarizationSuggestion` — the "Summary" message (`kQ`, v1companion.js)
| Field | Type | Drives |
|---|---|---|
| `answerRecord` | scalar (string, `answerRecords/*` resource name) | The `AnswerRecord` this summary's feedback gets patched onto — `companion-agent-summary`'s copy/edit/feedback actions all key off this. |
| `baselineModelVersion` | scalar (string) | Which model produced the summary. |
| `confidence` | scalar (number) | Model confidence score. |
| `sortedTextSections` | repeated\<`jQ`\> | **The one the UI actually renders** — an ordered list of sections, each `{section, summary}`. |
| `text` | scalar (string) | Deprecated flattened full-text version of the summary; still populated by the API but not read by `companion-agent-summary`'s render path. |
| `textSections` | map\<string,string\> | Deprecated unordered section map (same data as `sortedTextSections`, no order); also not read by the render path. |

### `Summary.TextSection` (`jQ`, v1companion.js — and its byte-identical twin `rQ` under `GeneratorSuggestion.SummarySuggestion`)
| Field | Type | Drives |
|---|---|---|
| `section` | scalar (string) | **Rendered verbatim as the section title** (`data-test-id="summary-section-label"`). There is no client-side enum or title-casing map — whatever string the model returns (e.g. `"Situation"`, `"Action"`, `"Resolution"`, `"Follow-up"`) is what the agent sees. |
| `summary` | scalar (string) | The section's body text; editable in place (see "What you can push"). |

### `AnswerRecord` (`$M`, v1companion.js)
| Field | Type | Drives |
|---|---|---|
| `name` | scalar (string, `answerRecords/*`) | Resource identity; the PATCH/GET path parameter. |
| `answerFeedback` | message\<`ZM`\> | See below — this is the whole feedback surface. |
| `agentAssistantRecord` | message\<`cM`\> | Which suggestion this record is attached to (article, FAQ, Dialogflow-assist, or generator/summary suggestion). |
| `dataSource` | enum (`TK`): `DATA_SOURCE_UNSPECIFIED`, `MEMCACHE`, `SPANNER` | Storage backend. Present in the bundle but not in Google's public REST reference for `AnswerRecord` — treat as internal/undocumented. |
| `message` | scalar (untyped in bundle) | Present in the bundle's field list but not in the public `AnswerRecord` proto either — undocumented; no read site was found for it in either bundle. |
| `expireTime` | scalar (string, timestamp) | TTL on the record. Same undocumented-field caveat as above. |

### `AnswerFeedback` (`ZM`, v1companion.js) — matches Google's public `AnswerFeedback` proto exactly
| Field | Type | Drives |
|---|---|---|
| `correctnessLevel` | enum (`SK`): `CORRECTNESS_LEVEL_UNSPECIFIED`, `NOT_CORRECT`, `PARTIALLY_CORRECT`, `FULLY_CORRECT` | Thumbs up = `FULLY_CORRECT`; thumbs down = `NOT_CORRECT`; the connector's auto-generated "Undo" resets it to `CORRECTNESS_LEVEL_UNSPECIFIED`. `PARTIALLY_CORRECT` exists in the enum but no dispatch site sets it in either bundle. |
| `clicked` | scalar (bool) | Whether the agent clicked/used the suggestion. |
| `clickTime` | scalar (string, timestamp) | When it was clicked. |
| `displayed` | scalar (bool) | Whether the suggestion was ever shown. |
| `displayTime` | scalar (string, timestamp) | When it was shown. |
| `agentAssistantDetailFeedback` | message\<`bM`\> | Structured, feature-specific feedback (below). |

### `AgentAssistantDetailFeedback` (`bM`, v1companion.js)
| Field | Type | Drives |
|---|---|---|
| `answerRelevance` | enum (`MK`): `ANSWER_RELEVANCE_UNSPECIFIED`, `IRRELEVANT`, `RELEVANT` | Generic relevance rating. |
| `documentCorrectness` | enum (`NK`): `DOCUMENT_CORRECTNESS_UNSPECIFIED`, `CORRECT`, `INCORRECT` | Generic source-document correctness rating. |
| `documentEfficiency` | enum (`OK`): `DOCUMENT_EFFICIENCY_UNSPECIFIED`, `EFFICIENT`, `INEFFICIENT` | Generic source-document efficiency rating. |
| `summarizationFeedback` | message\<`aM`\> | **The summary-edit feedback shape** — populated by `companion-agent-summary`'s Save button. |
| `agentCoachingFeedback` | message\<`YL`\>: `{usefulInstruction, usefulArticleSnippet, sampleResponse, toolCallInfo, agentActionSuggestion}` | Out of this domain (Agent Coaching). |
| `knowledgeSearchFeedback` | message\<`$L`\>: `{answerCopied: bool, clickedUris: repeated<string>}` | Out of this domain (Knowledge Search). |
| `knowledgeAssistFeedback` | message\<`ZL`\>: `{answerCopied: bool, clickedUris: repeated<string>}` | Out of this domain (Knowledge Assist). |

`RK` (`FEEDBACK_TYPE_UNSPECIFIED`, `AFFIRMATIVE`, `CONSTRUCTIVE`) also exists in the bundle near these enums but no field in `bM`'s tree references it in either bundle — it belongs to a sibling feature (INFERRED: agent-coaching free-text feedback) not exercised here.

### `SummarizationFeedback` (`aM`, v1companion.js) — the summary-edit shape
| Field | Type | Drives |
|---|---|---|
| `startTimestamp` | scalar (string, timestamp) | When the summary was first shown/generated (echoed from the summary's own `startTimestamp`, tracked client-side). |
| `submitTimestamp` | scalar (string, timestamp) | When the edit was saved — set to `new Date().toISOString()` at save time (`mW`, v1companion.js). |
| `summaryText` | scalar (string) | Deprecated flattened edited text (field exists; no write site found for it — the UI only ever writes `textSections`). |
| `textSections` | map\<string,string\> | **section → edited summary text**, keyed by the same `section` strings the model returned. Built as `Object.fromEntries(sections.map(s => [s.section, editedTextOrOriginal]))` (`mW`, v1companion.js). |

### `AgentAssistantRecord` (`cM`, v1companion.js) — oneof-style wrapper
| Field | Type | Drives |
|---|---|---|
| `articleSuggestionAnswer` | message\<`dM`\>: `{title, uri, snippets, confidence, metadata, answerRecord}` | Knowledge/article suggestions. Out of this domain. |
| `faqAnswer` | message\<`fM`\> | FAQ suggestions. Out of this domain. |
| `dialogflowAssistAnswer` | message\<`eM`\> | Dialogflow-assist suggestions. Out of this domain. |
| `generatorSuggestion` | message\<`gM`\> | **This is what a summary's `AnswerRecord` carries.** |

### `GeneratorSuggestion` (`gM`, v1companion.js)
| Field | Type | Drives |
|---|---|---|
| `summarySuggestion` | message\<`TN`\>: `{summarySections: repeated<rQ {section, summary}>}` | **Same section/summary shape as `sortedTextSections` above**, reachable at `answerRecord.agentAssistantRecord.generatorSuggestion.summarySuggestion.summarySections`. |
| `freeFormSuggestion`, `agentCoachingSuggestion`, `translationSuggestion`, `agentFeedbackSuggestion`, `customerMessageSuggestion`, `toolCallInfo` | messages | Other generator-backed features. Out of this domain. |

### `disabled-features` — full enum (`VJ`, v1companion.js)
Validated by `XJ()` against `VJ.includes(b)`; unrecognized comma-separated tokens are dropped with `console.error('Unrecognized features requested: "..."'` and the feature stays enabled. All 11 recognized values:

```
AGENT_COACHING
COMPANION_AGENT
CONVERSATION_SUMMARIZATION
DIALOGFLOW_ASSIST
KNOWLEDGE_ASSIST
KNOWLEDGE_ASSIST_V2
KNOWLEDGE_SEARCH
LIVE_TRANSLATION
PROACTIVE_GENERATIVE_KNOWLEDGE_ASSIST
SMART_REPLY
TOOL
```

`CONVERSATION_SUMMARIZATION` is the one that gates this domain: it is read on the root `<agent-assist-companion-agent>` element's `disabled-features` attribute (input alias `customerDisabledFeatures`, class `aX`), threaded down through the tree, and combined with the conversation profile's own supported-feature list (`WJ(conversation)`) via `qS()` (a method returning `WJ(conversation).filter(f => !customerDisabledFeatures.includes(f))`, v1companion.js). `companion-agent-reactive-container`'s tab list (`YG`) filters out the `"summarize"` tab entirely — not just its contents — whenever `qS().includes("CONVERSATION_SUMMARIZATION")` is false.

## What you can push

**A host CAN:**
- Trigger a summary on demand by dispatching `conversation-summarization-requested` with just `{conversationName, nonce}` — this is exactly what the built-in "Generate"/refresh button does.
- Get finer control than the built-in button by dispatching the same event with a populated `request: {contextSize, latestMessage}` — the connector forwards whatever is in `request` straight to the REST body ("`m||{}`"); nothing validates or overrides it. (VERIFIED from the connector effect code; the specific field names `contextSize`/`latestMessage` are INFERRED from the response's echo fields and the public REST API.)
- Submit any feedback gesture yourself by dispatching `patch-answer-record-requested` — thumbs up/down (`correctnessLevel`), an undo (`CORRECTNESS_LEVEL_UNSPECIFIED`), or a summary-section edit (`answerFeedback.agentAssistantDetailFeedback.summarizationFeedback`) — with the matching `updateMask`. Two exact masks are confirmed in the bundles: `"answerFeedback"` (whole-submessage patch, used by the connector's own smart-reply-click auto-feedback and matching the shape of a thumbs click) and `"answerFeedback.agentAssistantDetailFeedback.summarizationFeedback"` (used by the summary Edit→Save flow). Per-button masks for a dedicated thumbs-up/thumbs-down/dismiss UI were not found in either bundle (see Confidence) — by symmetry with the confirmed example, a plain `"answerFeedback"` mask is the most defensible choice for a simple correctness-only patch.
- Suppress the post-feedback "Undo" snackbar per-patch via `suppressUndoSnackbar: true`, and control exactly what the Undo restores via `previousAnswerRecord`.
- Disable the whole Summary tab (and stop any auto-summarization-before-handoff from firing, since the connector only fires it as a side effect of `handoff-requested` processing, which is independent of `disabled-features` — see Confidence) by putting `CONVERSATION_SUMMARIZATION` in the root element's `disabled-features` attribute. This does not require any JS — it's a plain HTML attribute.
- Listen for `snackbar-notification-requested` to catch the Undo-feedback toast generically (shared with other features, not summarization-specific).

**A host CANNOT:**
- Control the Settings tab's theme choice from the host page. `companion-agent` (`WW`, the top internal component wrapping the reactive container) declares `theme` as a **local writable signal initialized to `"light"`, with no corresponding entry in its Angular `inputs` map** — meaning there is no attribute or property on `<agent-assist-companion-agent>` that sets it. The only way `theme` changes is the end user picking Light/Dark/System from the Settings-tab dropdown itself. The change is never re-dispatched onto `window._uiModuleEventTarget` either — it's pure internal component state (an Angular two-way `themeChange`/`theme` binding confined to the `companion-agent → companion-agent-reactive-container → companion-agent-runtime-settings` chain).
- Customize, extend, or rename anything else on the Settings tab — its entire template is one `<mat-form-field>` with three fixed `<mat-option>`s (Light Mode / Dark Mode / Use System Settings) under one "Advanced options › Theme" heading. There is no toggle for auto-summarization, no data-retention control, no model/version picker — nothing else is rendered by `companion-agent-runtime-settings` (`ST`, v1companion.js) in this bundle.
- Rely on a `disable-auto-conversation-summarization` boolean anywhere in these two bundles — see Confidence; the string does not appear in either file.
- Rename or retitle a summary's sections. `summary-section-label` renders the API's raw `section` string with no lookup table.
- Assume `dismiss` produces a distinct `AnswerFeedback` field — the proto has no `dismissed` boolean; only `correctnessLevel`/`clicked`/`displayed`/`agentAssistantDetailFeedback` exist on `AnswerFeedback` in this bundle.

## Fully populated example

Healthcare-payer scenario: member Denise Alvarez calls about a denied pharmacy claim for a GLP-1 prescription. Below is (1) the full `conversation-summarization-received` a host would observe, with multiple sections, and (2) a full `patch-answer-record-requested`/`-received` pair for a thumbs-up on that summary's `AnswerRecord`.

```js
const bus = window._uiModuleEventTarget;
const conversationName =
  'projects/optum-payer-demo/locations/global/conversations/pharmacy-claim-556213';
const answerRecordName =
  'projects/optum-payer-demo/locations/global/answerRecords/ar-9f21e6a0';

// --- 1. Module asks for a summary (this is what the built-in "Generate" button sends) ---
bus.dispatchEvent(new CustomEvent('conversation-summarization-requested', {
  detail: {
    nonce: 'b6b7b8b9-0001-4a2b-9c3d-1e2f3a4b5c6d',
    conversationName,
    // A host-authored dispatch CAN add this; the built-in button never does.
    request: {
      contextSize: 50,
      latestMessage: `${conversationName}/messages/00000042`,
    },
  },
}));

// --- 2. Connector responds with the full SuggestConversationSummaryResponse ---
bus.dispatchEvent(new CustomEvent('conversation-summarization-received', {
  detail: {
    nonce: 'b6b7b8b9-0001-4a2b-9c3d-1e2f3a4b5c6d',
    conversationName,
    response: {                              // SuggestConversationSummaryResponse (lQ)
      contextSize: 42,
      latestMessage: `${conversationName}/messages/00000042`,
      summary: {                             // ConversationSummarizationSuggestion (kQ)
        answerRecord: answerRecordName,
        baselineModelVersion: 'gemini-2.5-flash-summarization-002',
        confidence: 0.91,
        // Deprecated flattened fields — still populated by the API, ignored by the renderer:
        text:
          'Member Denise Alvarez called about a denied pharmacy claim for Ozempic. ' +
          'Agent found the denial was due to a missing prior authorization and submitted ' +
          'an expedited PA request. Member will hear back within 24 hours.',
        textSections: {
          Situation:
            'Member Denise Alvarez (member ID W-4471982) called regarding pharmacy claim ' +
            '#PHM-88213071 for Ozempic (semaglutide) 1mg, which was denied at point of sale ' +
            'on 2026-08-29.',
          Action:
            "Agent verified the member's identity and plan (Choice Plus PPO), pulled the " +
            "claim, and confirmed with the pharmacy benefit manager that the denial reason " +
            "was 'prior authorization required — not on file.' Agent checked the member's " +
            "chart notes for a qualifying A1C result on file.",
          Resolution:
            'Agent submitted an expedited prior-authorization request (PA #EPA-2209481) on ' +
            "the member's behalf using the on-file A1C result, and manually flagged the " +
            'claim for reprocessing pending PA approval.',
          'Follow-up':
            'Member will be notified of the PA decision by automated call and secure portal ' +
            'message within 24 hours; agent advised member to keep the pharmacy on hold ' +
            'rather than pay out of pocket.',
        },
        // The field the UI actually renders, in display order:
        sortedTextSections: [
          {
            section: 'Situation',
            summary:
              'Member Denise Alvarez (member ID W-4471982) called regarding pharmacy claim ' +
              '#PHM-88213071 for Ozempic (semaglutide) 1mg, which was denied at point of sale ' +
              'on 2026-08-29.',
          },
          {
            section: 'Action',
            summary:
              "Agent verified the member's identity and plan (Choice Plus PPO), pulled the " +
              "claim, and confirmed with the pharmacy benefit manager that the denial reason " +
              "was 'prior authorization required — not on file.' Agent checked the member's " +
              "chart notes for a qualifying A1C result on file.",
          },
          {
            section: 'Resolution',
            summary:
              'Agent submitted an expedited prior-authorization request (PA #EPA-2209481) on ' +
              "the member's behalf using the on-file A1C result, and manually flagged the " +
              'claim for reprocessing pending PA approval.',
          },
          {
            section: 'Follow-up',
            summary:
              'Member will be notified of the PA decision by automated call and secure portal ' +
              'message within 24 hours; agent advised member to keep the pharmacy on hold ' +
              'rather than pay out of pocket.',
          },
        ],
      },
    },
  },
}));

// --- 3. Agent clicks thumbs-up on the summary in companion-agent-summary ---
bus.dispatchEvent(new CustomEvent('patch-answer-record-requested', {
  detail: {
    payload: {
      conversationName,
      answerRecord: {                        // AnswerRecord ($M) — partial patch body
        name: answerRecordName,
        answerFeedback: {                    // AnswerFeedback (ZM)
          correctnessLevel: 'FULLY_CORRECT',
          clicked: true,
          clickTime: '2026-09-02T18:04:11.203Z',
          displayed: true,
          displayTime: '2026-09-02T18:03:58.777Z',
        },
      },
      suppressUndoSnackbar: false,
    },
    options: { updateMask: 'answerFeedback' },
  },
}));

// --- 4. Connector responds with the full patched AnswerRecord ---
bus.dispatchEvent(new CustomEvent('patch-answer-record-received', {
  detail: {
    conversationName,
    payload: {                               // AnswerRecord ($M), full resource, post-patch
      name: answerRecordName,
      answerFeedback: {
        correctnessLevel: 'FULLY_CORRECT',
        clicked: true,
        clickTime: '2026-09-02T18:04:11.203Z',
        displayed: true,
        displayTime: '2026-09-02T18:03:58.777Z',
        agentAssistantDetailFeedback: null,
      },
      agentAssistantRecord: {                // AgentAssistantRecord (cM)
        generatorSuggestion: {                // GeneratorSuggestion (gM)
          summarySuggestion: {                 // GeneratorSuggestion.SummarySuggestion (TN)
            summarySections: [                  // repeated<rQ {section, summary}> — mirrors
                                                 // the sortedTextSections above
              { section: 'Situation', summary: '...same text as above...' },
              { section: 'Action', summary: '...same text as above...' },
              { section: 'Resolution', summary: '...same text as above...' },
              { section: 'Follow-up', summary: '...same text as above...' },
            ],
          },
        },
      },
      // Undocumented fields present in the bundle's generated class but not in Google's
      // public AnswerRecord REST reference — populate only if your backend actually returns
      // them; do not assume every deployment sets these.
      expireTime: '2026-10-02T18:03:58.777Z',
      dataSource: 'SPANNER',
      message: null,
    },
  },
}));

// --- 5. Bonus: editing a section's text in the Summary tab and saving it ---
// (This is what companion-agent-summary's "Edit" -> "Save" buttons send -- a deeper
// FieldMask that patches only the edit-feedback sub-message, not correctnessLevel.)
bus.dispatchEvent(new CustomEvent('patch-answer-record-requested', {
  detail: {
    payload: {
      conversationName,
      answerRecord: {
        name: answerRecordName,
        answerFeedback: {
          agentAssistantDetailFeedback: {
            summarizationFeedback: {           // SummarizationFeedback (aM)
              startTimestamp: '2026-09-02T18:03:58.777Z',
              submitTimestamp: '2026-09-02T18:07:22.914Z',
              textSections: {
                // Only sections the agent actually edited need to be present; unedited
                // sections fall back to the original model text (see mW, v1companion.js).
                Resolution:
                  'Agent submitted an expedited prior-authorization request (PA #EPA-2209481) ' +
                  "and confirmed with the member's prescriber's office that supporting " +
                  'clinical notes were faxed the same day.',
              },
            },
          },
        },
      },
    },
    options: { updateMask: 'answerFeedback.agentAssistantDetailFeedback.summarizationFeedback' },
  },
}));

// --- 6. Host-side gate: turn summarization off entirely (plain HTML, no JS) ---
// <agent-assist-companion-agent
//   channel="chat"
//   disabled-features="CONVERSATION_SUMMARIZATION">
// </agent-assist-companion-agent>
```

## Confidence

**VERIFIED (matches task's given ground truth):**
- Bus is `window._uiModuleEventTarget`.
- `conversation-summarization-requested` -> `conversation-summarization-received`, `patch-answer-record-requested` -> `patch-answer-record-received`, `answer-record-requested` -> `answer-record-received` are real request/response pairs, module-emits-request / connector-fulfills-response.
- `disabled-features` is a comma-separated list on `<agent-assist-companion-agent>` including `CONVERSATION_SUMMARIZATION`.
- `patch-answer-record` carries `{payload:{conversationName, answerRecord}, options:{updateMask}}`.
- Tabs: "Your assistant" (`assistant`), "Settings" (`settings`) confirmed; the reactive container actually renders 4 tabs total -- the task's list plus a `"summarize"` tab (label "Summary") and `"tool_history"` (label "Tool history").
- `companion-agent-summary`, `companion-agent-runtime-settings`, `dismiss-suggestion-button` all exist as real Angular component selectors in `v1companion.js`.

**READ FROM BUNDLE (directly traced to code, high confidence):**
- Full field trees for `AnswerFeedback` (`ZM`), `AgentAssistantDetailFeedback` (`bM`), `SummarizationFeedback` (`aM`), `AnswerRecord` (`$M`), `AgentAssistantRecord` (`cM`), `GeneratorSuggestion`/`SummarySuggestion` (`gM`/`TN`/`rQ`), `ConversationSummarizationSuggestion` (`kQ`), `SuggestConversationSummaryResponse` (`lQ`), and `Summary.TextSection` (`jQ`).
- `CorrectnessLevel` enum: `CORRECTNESS_LEVEL_UNSPECIFIED`, `NOT_CORRECT`, `PARTIALLY_CORRECT`, `FULLY_CORRECT` (`SK`).
- The complete 11-value `disabled-features` enum (`VJ`) and its validation function (`XJ`) -- independently cross-checked against a sibling doc in this same `docs/reference/google-ui-modules/` directory (`connector-and-bus.md`), which lists the identical 11 values from the identical variable.
- `companion-agent-runtime-settings`'s entire rendered template is exactly one theme `<mat-select>` (Light/Dark/System) under "Advanced options" -- no other setting exists in this bundle.
- `theme` on `companion-agent` (`WW`) is a local signal with no matching `inputs:` entry -- not host-settable.
- Section titles (`summary-section-label`) render the raw `section` string with no client-side title map.
- The one automatic (non-button-driven) summarization trigger found in these bundles fires from the connector's `handoff-requested` handler, gated on the conversation having >=1 message -- not from any visible timer, message-count threshold, or feature flag.
- Two concrete `updateMask` string literals: `"answerFeedback"` (used by the connector's own smart-reply-click auto-feedback, structurally identical to a thumbs click) and `"answerFeedback.agentAssistantDetailFeedback.summarizationFeedback"` (summary edit-save).
- REST method mappings: `suggestConversationSummary` (POST), `answerRecords.patch` (PATCH), `answerRecords.get` (GET), all on API version `v2beta1`.

**INFERRED (plausible, not directly evidenced in these two bundles):**
- `SuggestConversationSummaryRequest`'s exact field names (`contextSize`, `latestMessage`) -- no generated class exists for the request; inferred from the response's echo fields and Dialogflow ES's public REST surface.
- Per-gesture `updateMask` values for a dedicated thumbs-up/thumbs-down/dismiss button UI -- no such component exists in either bundle (only the generic `oU`/`PU` dispatcher and the two concrete call sites above were found). The "dismiss" gesture specifically has **no** evidenced mapping to any `AnswerFeedback` field -- the proto simply has no `dismissed` boolean in this bundle.
- `dismiss-suggestion-button` is real, but it dismisses a **workflow suggestion banner** ("Dismiss suggested workflow"), not an answer-record/summary feedback action -- the task's framing of it as feedback-adjacent does not match what the bundle shows it doing.
- `answer-record-requested`'s `conversationName` resolution via a shared "active conversation" observable rather than the event detail itself (moderate confidence -- the exact identity of the shared stream `f` wasn't independently pinned down).
- `expireTime`, `dataSource`, and `message` on `AnswerRecord` -- present in the generated class's field list but absent from Google's public REST reference for this resource; no read/write site for `message` was found in either bundle.

**NOT FOUND -- do not assume it exists in these bundles:**
- `disable-auto-conversation-summarization`. The literal string (in any casing/hyphenation variant searched: `disable-auto-conversation-summarization`, `disableAutoConversationSummarization`, `autoConversationSummarization`, `auto-conversation-summarization`) does not appear anywhere in `v1common.js` or `v1companion.js`. The only automatic summarization trigger present is the handoff-driven one described above, and nothing in either bundle reads a boolean to gate it. This may be implemented in a different bundle/version not supplied for this analysis, or the attribute name in current docs may not match what these specific bundle versions actually ship.
