# Proactive Guidance ("Next best action" card)

The Next Best Action panel (`companion-agent-next-best-action-container`) is a pager over a client-derived list of "suggestion" cards, built entirely on the client from the raw `analyze-content-response-received` history of one conversation — there is no server-pushed "current suggestion" pointer. Three kinds of card exist (`reply_or_action`, `historical_workflow`, `suggested_workflow`), each derived from `guidance` objects on `companionSuggestion.guidances[]` by a pure function that runs on every store update, and the whole panel is swapped out for a sibling "active workflow" panel whenever a guidance reports a `RUNNING` workflow. This doc covers the guidance shape, the pager/index mechanics, the two buttons that live on the card, and — because two rendering gates turned out to be undocumented and non-obvious — exactly why `suggestedWorkflows` and `toolCalls` failed to mount in the parent's live test.

## Events

| Event | Direction | When it fires |
|---|---|---|
| `analyze-content-requested` | element → connector | Host/composer sends a message, or a workflow is launched (see "What you can push"). Carries a `nonce` the element generates. |
| `analyze-content-response-received` | connector → element | Connector's HTTP response to the above, paired back by `nonce`. This is the sole feed for guidances. An unmatched `nonce` is dropped silently (verified in the connector's reducer — see Confidence). |
| `suggested-message-selected` | element → host | Fired when the card's "Send suggestion as message" button is clicked, passing the guidance's `suggestedReply` text. |
| `patch-answer-record-requested` | element → connector | Exists in the wire protocol (answer-record feedback/undo) but **no button inside the NBA card's own templates dispatches it** — see "What you can push". Documented here only because the task asked for it; it belongs to the reactive/feedback surface. |
| `patch-answer-record-received` | connector → element | Connector's response to a patch request. Not observed to affect the NBA card. |

### `analyze-content-response-received`

```ts
type AnalyzeContentResponseReceivedDetail = {
  conversationName: string;
  payload: {
    nonce: string;                 // correlates to the analyze-content-requested that triggered this
    response?: AnalyzeContentResponse;  // absent/undefined => treated as a no-op (see bX in Confidence)
    // Observed on the real connector's dispatch but NOT read by the ingestion reducer
    // (bX only destructures {nonce, response} off payload) — harmless passengers if you omit them:
    type?: string;
    participant?: unknown;
    request?: unknown;
  };
};
```

Only `nonce` and `response` are consumed. If `nonce` does not match a pending `analyze-content-requested`, the whole event is dropped (`findIndex` returns `-1`, the reducer returns state unchanged) — matches the established fact.

`response.message.createTime` is **defaulted by the connector** to `new Date().toISOString()` (receipt time) if the host omits it, before the event ever reaches guidance processing. A host does **not** need to supply this field for guidances to render; if omitted, the card's timestamp reflects browser receipt time, not any business time.

```ts
type AnalyzeContentResponse = {          // breadcrumb: RM
  message?: {                            // breadcrumb: VM (Dialogflow Message resource)
    name?: string;
    content?: string;
    createTime?: string;                 // RFC3339 — sort key + timestamp source for every card kind
    participantRole?: string;
    // + languageCode, sendTime, participant, sentimentAnalysis, etc. (message resource, not this doc's concern)
  };
  humanAgentSuggestionResults?: HumanAgentSuggestionResult[];  // breadcrumb: SM — repeated
  endUserSuggestionResults?: HumanAgentSuggestionResult[];     // same item shape, not used by this card
  // + automatedAgentReply, dtmfParameters, recordedAudioUri, replyAudio, replyText, toolCalls (top-level, unrelated)
};

type HumanAgentSuggestionResult = {      // breadcrumb: SM — a oneof-ish grab-bag; only this field matters here
  generateCompanionSuggestionsResponse?: GenerateCompanionSuggestionsResponse;
  // + error, suggestArticlesResponse, suggestKnowledgeAssistResponse, suggestFaqAnswersResponse,
  //   suggestSmartRepliesResponse, suggestDialogflowAssistsResponse, suggestEntityExtractionResponse,
  //   suggestConversationGuidancesResponse, generateSuggestionsResponse — all sibling-owned or unused here
};

type GenerateCompanionSuggestionsResponse = {   // breadcrumb: NN
  answerRecord?: string;         // NOT gated on for the proactive path (see Confidence — corrects a nuance)
  companionSuggestion?: CompanionSuggestion;     // breadcrumb: CN
  latestMessage?: string;
  suggestionIndex?: number;
};

type CompanionSuggestion = {     // breadcrumb: CN — matches established facts exactly
  guidances?: Guidance[];        // repeated<Guidance> (breadcrumb: yN)
  reactiveResponse?: unknown;    // message<BN> — reactive sibling's domain
};
```

## Shapes

### `Guidance` (breadcrumb: `yN`)

Exact field list, decoded from `yN.prototype.l()`:

| Field | Type | Drives |
|---|---|---|
| `instructionSource` | message\<InstructionSource\> (breadcrumb: `AN`) | Card header title (`displayName`) and icon when this is a `reply_or_action` card |
| `suggestedAction` | scalar (string) | Body "header" text — a plain sentence, no button of its own |
| `suggestedReply` | scalar (string) | Body message text, rendered through `companion-agent-grounding` (mode `"proactive"`) with a "send as message" button next to it |
| `groundingMetadata` | message\<GroundingMetadata\> (breadcrumb: `zN`) | Passed straight through to `companion-agent-grounding` alongside `suggestedReply` — citations sibling, not detailed here |
| `knowledgeSources` | repeated\<KnowledgeSource\> (breadcrumb: `lN`) | **Read by the card's mapping code but not rendered anywhere in the NBA templates** — knowledge sibling's domain; the field exists on the wire and survives into the derived suggestion object, it's just not drawn |
| `suggestedQueriesAndAnswers` | repeated\<`{query, answer}`\> (breadcrumb: `mN`) | Same as above — carried, not rendered by this card |
| `suggestedWorkflows` | repeated\<WorkflowSummary\> (breadcrumb: `nN`, fields `workflow`/`displayName`/`description`, all scalar) | Feeds the aggregate `suggested_workflow` card — see "How multiple guidances paginate" for the non-obvious aggregation rule |
| `toolCalls` | repeated\<ToolCallEntry\> (breadcrumb: `wN` → `{toolCallInfo: {toolCall, toolCallResult}}`, `toolCallInfo` breadcrumb `QN`, `toolCall` breadcrumb `RN`) | Feeds the card's `tool-list`; gated hard on `toolCall.state` — see "toolCalls gate" below |
| `workflowState` | message\<WorkflowState\> (breadcrumb: `xN`) | If present with a terminal `state`, this guidance becomes a `historical_workflow` card instead of a `reply_or_action` candidate (mutually exclusive — see below) |

### `InstructionSource` (breadcrumb: `AN`) — in full

Decoded from `AN.prototype.l()`: `keys: actions, condition, displayDetails, displayName, metadata, triggerEvent`.

| Field | Type | Notes |
|---|---|---|
| `displayName` | scalar (string) | **Card heading** — verified live |
| `displayDetails` | scalar (string) | Not read anywhere in the NBA templates traced (`tV()` only reads `displayName`/`title`); carried but unrendered in this card |
| `condition` | scalar (string) | Looks like a CEL-ish trigger-condition expression string; not rendered |
| `actions` | repeated\<`{description: string}`\> (breadcrumb: `bO`) | Each item is one scalar `description` field; not rendered by this card |
| `metadata` | **map** (`ta` descriptor, not `A`/`L`) — i.e. a plain `{[key: string]: string}` object, not a nested message | Not rendered by this card |
| `triggerEvent` | enum (breadcrumb: `dL`) | Not rendered by this card, but present on the wire |

`TriggerEvent` enum values actually referenced for this field (breadcrumb `dL`): `TRIGGER_EVENT_UNSPECIFIED`, `END_OF_UTTERANCE`, `CUSTOMER_MESSAGE`, `AGENT_MESSAGE`.

A sibling enum object elsewhere in the same bundle (breadcrumb `cL`/`QK`, used for a differently-named `triggeringEvent` field on an unrelated message) carries two more values with the same naming convention: `MANUAL_CALL`, `TOOL_CALL_COMPLETION`. Because this codebase generates a fresh, pruned enum object per call-site (dead-code elimination keeps only the values a given template actually branches on), it's plausible the wire type has all six values and the UI here just doesn't switch on the extra two. Treat the 4-value list as what's *consumed*, and the 6-value list as the *possible* wire vocabulary — flagged explicitly in Confidence.

### `WorkflowState` (breadcrumb: `xN`) — enough to explain `historical_workflow`

| Field | Type |
|---|---|
| `state` | enum\<`aL`\>: `EXECUTION_STATE_UNSPECIFIED`, `RUNNING`, `COMPLETED`, `MANUALLY_EXITED`, `FAILED` |
| `workflowDetails` | message\<WorkflowSummary\> (breadcrumb `nN` — same class used for `suggestedWorkflows` items) |
| `executionId` | scalar (string) |
| `error` | message (breadcrumb `qN`: `code`, `message`, `details`) |
| `steps`, `stepVariables`, `toolCallHistory` | repeated messages (breadcrumbs `rN`, `uN`, `vN`) — workflow-stepper sibling's domain, not expanded here |

A guidance becomes a `historical_workflow` card only if `state` is one of `COMPLETED` / `MANUALLY_EXITED` / `FAILED` **and** `workflowDetails.workflow` is set. It's deduped globally (across the whole conversation's guidance history) by `workflowDetails.workflow + "|" + executionId` — only the most-recent occurrence of a given workflow run ever produces a card; older repeats of the same run are silently dropped.

### The client-derived "suggestion" (internal — not on the wire)

The pager doesn't iterate `Guidance` objects directly; a mapping function (breadcrumb `OU`, with helpers `PU`/`QU`) turns the raw call history into a flat, kind-tagged array. This is purely a client-side view model:

```ts
type Suggestion =
  | {
      kind: "reply_or_action";
      id: string;              // `${answerRecordOfResponse}-${suggestedAction}-${suggestedReply}-${toolAnswerRecords.join("-")}` — internal identity, not a wire field
      title: string;           // = instructionSource?.displayName ?? "Suggestion"
      description: string;     // = suggestedAction ?? ""
      suggestedReply: string;  // = suggestedReply ?? ""
      groundingMetadata?: GroundingMetadata;
      zI?: string[];           // answerRecord names pulled from toolCalls[].toolCallInfo.toolCall.answerRecord
      timestamp: Date;         // = response.message.createTime of the call this guidance came from
    }
  | {
      kind: "historical_workflow";
      id: string;              // `${answerRecordOfResponse}-historical-workflow-${workflow}|${executionId}`
      timestamp: Date;
      te: WorkflowState;       // full WorkflowState object, terminal
    }
  | {
      kind: "suggested_workflow";
      id: string;              // `${answerRecordOfResponse}-workflows`
      timestamp: Date;
      suggestedWorkflows: WorkflowSummary[];  // flattened from every guidance of ONE call — see below
    };
```

A guidance qualifies for `reply_or_action` only when **`!workflowState` AND (`suggestedAction` OR `suggestedReply` OR non-empty `toolCalls`)**. A guidance with `workflowState` set can never also become a `reply_or_action` card — the two kinds are mutually exclusive per guidance.

### `toolCalls` gate (why `companion-agent-tool` didn't mount)

Tracing the tool-list filter (`nR()` on the container, backed by a service keyed off `toolCallInfo.toolCall.answerRecord`): a `toolCalls[]` entry only renders as `companion-agent-tool` when

```
guidance.toolCalls[i].toolCallInfo.toolCall.state === "NEEDS_CONFIRMATION"
```

`ToolCall.State` (breadcrumb `NL`) has exactly three values: `STATE_UNSPECIFIED`, `TRIGGERED`, `NEEDS_CONFIRMATION`. Any other state (including the field being absent) makes the tool invisible even though the data is present and otherwise well-formed — this card's tool list is specifically a "confirm before running" affordance, not a general tool-activity display. Separately, every `toolCalls[]` entry across the whole guidance history is run through an assertion (`Gc(...)`, breadcrumb) requiring `toolCallInfo.toolCall.answerRecord` to be non-null — a missing `answerRecord` on any tool call throws inside the shared computed signal that builds this map, which can break tool-list rendering for *every* guidance, not just the offending one.

### `suggestedWorkflows` aggregation (why `companion-agent-suggested-workflow` didn't mount)

`suggestedWorkflows` is **not** rendered per-guidance. All `suggestedWorkflows` entries are flattened across every guidance belonging to a single call, and only for the single most-recent call in the whole conversation (the call whose `response.message.createTime` sorts first) — any `suggestedWorkflows` set on a guidance belonging to an older call is discarded entirely and never becomes a card. The resulting single aggregate card is appended to the suggestions array **after** any `reply_or_action`/`historical_workflow` cards produced by that same call's other guidances.

Consequence: if the same (most recent) response also contains a guidance with `suggestedAction`/`suggestedReply`/`toolCalls`, that `reply_or_action` card lands at pager index 0, and the `suggested_workflow` card lands one or more slots *behind* it — the pager needs to be stepped with "previous" to reach it. A live test that only checks index 0 will conclude the workflow card "didn't mount" when it actually rendered further back in the same pager. This is the most likely, code-traceable explanation for the established non-mount observation; I could not fully rule out an additional gate inside `companion-agent-suggested-workflow` itself without live access.

## What you can push

- **You control**: `suggestedAction` (plain text), `suggestedReply` (rendered as a message + grounded citations), `instructionSource.displayName` (the card's heading), a terminal `workflowState` (produces a `historical_workflow` card), `suggestedWorkflows` (produces the aggregate card, but only from your most-recent response), and `toolCalls` with `state: "NEEDS_CONFIRMATION"` (produces the confirm-before-running tool list).
- **Timestamp**: sourced from `response.message.createTime`; omit it and the connector fills in receipt time — you don't have to fabricate one, but you also can't push an arbitrary "as-of" time without it being overwritten if you leave it out and expect it preserved (it's read as given if present, defaulted only when absent).
- **Pager position resets out from under you**: the current-index signal is a computed that reads the whole derived `suggestions()` array and always resets to `0` when that array's reference changes. Any new `analyze-content-response-received` for the conversation — even one that adds/changes guidances unrelated to what the agent is currently looking at — snaps the pager back to the newest item and collapses the tool-list "show more" state. There is no way to push a guidance without disturbing wherever the human agent had navigated to. (Traceable to the code; not independently confirmed live — see Confidence.)
- **You cannot make the NBA card show at all while a workflow is `RUNNING`**: the whole `companion-agent-next-best-action-container` is swapped out for a sibling `companion-agent-active-workflow` panel whenever the most-recent call's guidances include one with `workflowState.state === "RUNNING"`. This is driven entirely by your data (you can trigger it, and you can't suppress it from within a guidance once it's true) — the two panels are mutually exclusive in the same slot.
- **Dismiss is invisible to you**: the "×" dismiss action that exists in this bundle for a suggested/active workflow is purely client-local state (an in-memory "hidden workflow ids" list) — clicking it never dispatches any bus event. Don't expect a host-observable signal when a human agent dismisses something.
- **Launching a suggested workflow round-trips through your own `analyze-content-requested` handler** (behind a confirmation dialog for the "active workflow" banner's launch button; no confirmation for the small in-card workflow-card's click), not a dedicated event — you'll see it as an ordinary request, distinguishable only by its `companionSuggestionInput.workflowState` payload shape.
- **The card the task asked about ("send-suggested-reply-button", pager crossfade classes) mostly isn't this card** — see the correction note in Confidence. The only two interactive controls that actually live inside `companion-agent-next-best-action-container` besides the pager are `send-suggestion-button` (sends `suggestedReply` as a message) and a generic `show-more-button` (expands the tool list past 3 items). There is no dismiss, no feedback, and no per-card "accept" affordance on `reply_or_action` or `historical_workflow` cards.

## Fully populated example

A single `analyze-content-response-received` carrying three guidances in one call: a `reply_or_action` guidance (with grounding, knowledge, Q&A, and a confirmable tool call), a completed workflow (→ `historical_workflow`), and a guidance offering an appeal workflow (→ aggregated `suggested_workflow`). Healthcare-payer content throughout.

```js
const detail = {
  conversationName: "projects/acme-payer-prod/locations/us-central1/conversations/conv-9f21ac",
  payload: {
    nonce: "n-7f3a2b91-c440-4e2d-9a11-5b6c2d0e441f",
    response: {
      message: {
        name: "projects/acme-payer-prod/locations/us-central1/conversations/conv-9f21ac/messages/msg-0098",
        content: "Can you tell me my remaining deductible, and what happened with my pharmacy prior auth?",
        createTime: "2026-09-02T14:32:07.418Z",
        participantRole: "END_USER"
      },
      humanAgentSuggestionResults: [
        {
          generateCompanionSuggestionsResponse: {
            answerRecord: "projects/acme-payer-prod/locations/us-central1/answerRecords/ar-set-20260902-01",
            latestMessage: "projects/acme-payer-prod/locations/us-central1/conversations/conv-9f21ac/messages/msg-0098",
            suggestionIndex: 0,
            companionSuggestion: {
              guidances: [
                // ---- Guidance 1: reply_or_action (pager index 0 — shown by default) ----
                {
                  instructionSource: {
                    displayName: "Verify deductible before quoting a number",
                    displayDetails: "Confirm the member's plan-year deductible accumulator via the claims tool before stating a dollar figure to avoid quoting a stale balance.",
                    condition: 'customer_intent == "deductible_inquiry"',
                    actions: [
                      { description: "Look up the member's current deductible accumulator" },
                      { description: "Confirm the plan year matches the date of service" }
                    ],
                    metadata: {
                      policy_id: "POL-PPO-GOLD-500",
                      source_system: "claims-adjudication-v3"
                    },
                    triggerEvent: "CUSTOMER_MESSAGE"
                  },
                  suggestedAction: "Confirm the member's year-to-date deductible before quoting a balance.",
                  suggestedReply: "You're on the PPO Gold 500 plan. Let me pull your exact deductible balance before I confirm a number — one moment.",
                  groundingMetadata: {
                    webSearchQueries: [],
                    searchEntryPoint: null,
                    groundingChunks: [
                      {
                        retrievedContext: {
                          uri: "kb://articles/ppo-gold-500-deductible",
                          title: "PPO Gold 500 — Deductible & OOP Max Summary",
                          text: "Individual deductible: $500 per plan year. Member responsibility resets each January 1."
                        }
                      }
                    ],
                    groundingSupports: [
                      {
                        segment: { startIndex: 0, endIndex: 33, text: "You're on the PPO Gold 500 plan." },
                        groundingChunkIndices: [0]
                      }
                    ]
                  },
                  knowledgeSources: [
                    {
                      knowledgeArticleTitle: "PPO Gold 500 — Deductible & OOP Max Summary",
                      knowledgeArticleUrl: "https://kb.internal.acmepayer.example/articles/ppo-gold-500-deductible",
                      knowledgeSnippet: "Individual deductible: $500/plan year. Family deductible: $1,000/plan year."
                    }
                  ],
                  suggestedQueriesAndAnswers: [
                    {
                      query: "What is the PPO Gold 500 individual deductible?",
                      answer: "$500 per plan year, member responsibility."
                    }
                  ],
                  suggestedWorkflows: [],
                  toolCalls: [
                    {
                      toolCallInfo: {
                        toolCall: {
                          tool: "projects/acme-payer-prod/locations/us-central1/tools/claims-deductible-lookup",
                          toolDisplayName: "Look up deductible balance",
                          toolDisplayDetails: "Queries the claims adjudication system for the member's real-time deductible accumulator.",
                          action: "GET_DEDUCTIBLE_BALANCE",
                          inputParameters: {
                            memberId: "MEM-88342091",
                            policyId: "POL-PPO-GOLD-500"
                          },
                          createTime: "2026-09-02T14:32:08.001Z",
                          answerRecord: "projects/acme-payer-prod/locations/us-central1/answerRecords/ar-toolcall-ded-001",
                          state: "NEEDS_CONFIRMATION"
                        },
                        toolCallResult: null
                      }
                    }
                  ],
                  workflowState: null
                },

                // ---- Guidance 2: terminal workflowState -> historical_workflow (pager index 1) ----
                {
                  instructionSource: null,
                  suggestedAction: null,
                  suggestedReply: null,
                  groundingMetadata: null,
                  knowledgeSources: [],
                  suggestedQueriesAndAnswers: [],
                  suggestedWorkflows: [],
                  toolCalls: [],
                  workflowState: {
                    state: "COMPLETED",
                    executionId: "exec-98f1-4b22-8a90-pharmacy-pa",
                    workflowDetails: {
                      workflow: "projects/acme-payer-prod/locations/us-central1/workflows/pharmacy-prior-auth",
                      displayName: "Pharmacy Prior Authorization",
                      description: "Submitted and tracked a prior-authorization request for a non-formulary medication (claim CLM-2026-0456123)."
                    },
                    steps: [],
                    stepVariables: [],
                    toolCallHistory: [],
                    error: null
                  }
                },

                // ---- Guidance 3: suggestedWorkflows -> aggregated suggested_workflow card (pager index 2) ----
                // Only counted because this is the single most-recent call in the conversation.
                {
                  instructionSource: null,
                  suggestedAction: null,
                  suggestedReply: null,
                  groundingMetadata: null,
                  knowledgeSources: [],
                  suggestedQueriesAndAnswers: [],
                  suggestedWorkflows: [
                    {
                      workflow: "projects/acme-payer-prod/locations/us-central1/workflows/pharmacy-prior-auth-appeal",
                      displayName: "Appeal Denied Prior Authorization",
                      description: "Starts an appeal for pharmacy claim CLM-2026-0456123, denied for non-formulary coverage of the prescribed medication."
                    }
                  ],
                  toolCalls: [],
                  workflowState: null
                }
              ],
              reactiveResponse: null
            }
          }
        }
      ]
    }
  }
};

window._uiModuleEventTarget.dispatchEvent(
  new CustomEvent("analyze-content-response-received", { detail, bubbles: true, composed: true })
);
```

Rendered result: the card opens on the reply_or_action guidance (deductible lookup, with a confirmable tool call and a "send as message" button next to the grounded reply). Clicking "previous" once steps to the completed Pharmacy Prior Authorization workflow card. Clicking "previous" again reaches the aggregated suggested-workflow card offering the appeal workflow. "Jump to latest" (›|) returns to index 0 from anywhere.

## Confidence

**VERIFIED (live, from established facts — not re-derived here):**
- Bus is `window._uiModuleEventTarget`.
- `analyze-content-response-received` detail is `{conversationName, payload:{nonce, response}}`.
- Suggestion path `humanAgentSuggestionResults[].generateCompanionSuggestionsResponse.{answerRecord, companionSuggestion}`.
- `companionSuggestion` = `{guidances, reactiveResponse}` exactly.
- `Guidance`'s 9-field list, with `groundingMetadata`/`instructionSource`/`workflowState` as MESSAGE and `knowledgeSources`/`suggestedQueriesAndAnswers`/`suggestedWorkflows`/`toolCalls` as REPEATED, `suggestedAction`/`suggestedReply` as SCALAR.
- `InstructionSource.displayName` is the card heading.
- `companion-agent-next-best-action-container` mounts; `companion-agent-suggested-workflow` and `companion-agent-tool` did not mount under plausible top-level data.

**READ FROM BUNDLE (this pass, code-traced, not independently re-verified live):**
- The pager (`nV`/`oV`/`ek`/`lw`/`SE`/jump-to-current), the `mV` component (breadcrumb) mapping, `OU`/`PU`/`QU` guidance→suggestion mapping, the `reply_or_action` eligibility rule, the `historical_workflow` terminal-state + dedup-by-`workflow|executionId` rule, the `suggested_workflow` most-recent-call-only aggregation rule, the `toolCalls` `NEEDS_CONFIRMATION` gate and the answerRecord assertion, `InstructionSource`'s full field list and types including `metadata` being a map (not a message), the `TriggerEvent` 4-value enum actually wired to this field, `WorkflowState`'s field list and its `State` enum, `GenerateCompanionSuggestionsResponse`'s 4 fields (including `latestMessage`/`suggestionIndex` beyond the established 2), `AnalyzeContentResponse.message.createTime` as the timestamp source and its connector-side default-fill, the nonce-mismatch silent-drop behavior (in the connector's own reducer, not just inferred), `suggested-message-selected` and its `{message}` detail, `patch-answer-record-requested`'s shape, the "Show more/Show less" toggle governing only the tool list (not the reply text), the mutual exclusivity between the NBA card and the "active workflow" panel driven by `workflowState.state === "RUNNING"`, and the client-local (non-dispatching) nature of workflow dismissal.
- **Correction to the task's assumptions**: `dismiss-suggestion-button` and `launch-suggestion-button` belong to the sibling `companion-agent-active-workflow` component (shown in place of, never alongside, the NBA card), not to `companion-agent-next-best-action-container`. `send-suggested-reply-button` and the `suggestion-crossfade-stack`/`suggestion-enter`/`suggestion-leave` animation classes belong to a workflow-step detail component (`companion-agent-step-details`), used for a workflow step's own suggested-reply UI. `suggestion-card` belongs to the reactive chat's empty-state quick-prompt list (`companion-agent-reactive-container`'s "initial-screen"). The NBA card's own CSS has zero animation/transition rules — switching between guidances via the pager is an instant re-render, not a crossfade. All of these were traced to their real owners in the same bundle; none of the strings were absent, they were simply attached to different components than the task described.

**INFERRED (reasoned from code shape, flagged as lower confidence):**
- The pager index resetting to 0 on *any* store update to the conversation's call history (not just NBA-relevant ones) — logically follows from the computed signal's dependency tracking, but not observed live.
- The `TriggerEvent` wire type possibly carrying 2 more values (`MANUAL_CALL`, `TOOL_CALL_COMPLETION`) than the 4 this UI's `instructionSource.triggerEvent` accessor exposes, based on a same-shaped sibling enum elsewhere in the bundle.
- The exact reason `companion-agent-suggested-workflow` didn't mount live is explained by pager-position (it renders behind a `reply_or_action` card at index 0) — this is the most code-consistent explanation found, but an additional internal gate inside that component could not be ruled out without live access.

No field, event, or button in this document was invented; anything not traceable to the bundle is called out above rather than guessed.
