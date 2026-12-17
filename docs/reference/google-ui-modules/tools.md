# Tools: tool calls, the tool card, Tool history, and tool actions

Covers everything under `companion-agent-tool` / `companion-agent-tool-history`: the full nested shape of a `toolCalls[]` entry (down through `toolCallInfo → {toolCall, toolCallResult}`), the wire vs. client-derived state machines, the two events that drive running/confirming a tool (`tool-action-requested`, `tool-action-response-received`, plus the STREAMING fold-in), and — the headline result — the traced minimal shape a host must push to get a tool card to mount at all. Everything here comes from `v1companion.js` (the `companion-agent-*` Angular elements) and `v1common.js` (the connector); breadcrumbs like `(NU)` name the minified class/function so this can be re-found in a future bundle dump.

## Current Replay rendering verification (2026-09-07)

The declarations below establish decodable fields, not that every field is drawn.
The current `ANALYZE_CONTENT` Replay bridge was tested against the actual Google
assets (`common.js` SHA-256 `499987687ab0374a23e9d21852889c310ac78a26b9e409161db90757974be3d9`,
`companion_agent.js` SHA-256 `24091679c37162af09a5b5d23e00067b21a3d0345e9f06b861538a2a347eb9df`).

A completed execution carried only under `reactiveResponse.toolCalls` did **not**
appear in chat or Tool history. Copying it onto a guidance made it appear in
history with the proactive lightbulb icon, changing the displayed origin.
Therefore the older assertion that nested reactive tool calls alone render a
reactive chip/history row is not established for this bundle and bridge.
The source agrees with this observation: `US()` extracts guidances only for the
tool map, `qE()` reads a separate `XX` collection, and the chat path looks up the
suggestion's `answerRecord` in that map instead of iterating nested tool calls.
This does not establish behavior for a different connector or streaming path.

Replay keeps the execution attached to its canonical answer and exposes a
labeled **Recorded reactive tool activity · host view** supplement; it does not
reclassify it as proactive to force a module card. The actual module continues
to render the recorded question, answer, and grounding. Proactive failed-tool
cards render an error and disabled Rerun; their message is inspected by expanding
the tool card. Completed tools use Tool history rather than an inline pending
card. These are authored rendering probes, not provider-origin captures.

Regression/evidence harness:
[`companion-replay-coverage.spec.ts`](../../../frontend/acceptance/companion-replay-coverage.spec.ts)
and [`replay-tool-policy.test.ts`](../../../frontend/src/cockpit/assist/uim/replay-tool-policy.test.ts).
The browser harness records the selected artifact identity and actual asset
hashes, checks both renderers, and rejects provider/API write requests.

## Events

| Event | Direction | When it fires |
|---|---|---|
| `tool-action-requested` | Element → Connector (`Pl` egress set) | The **Run**/**Rerun** button on a tool card is clicked (`yU` handler → `fc.AS(id, inputParameters)` (`NU`/companion-agent-tool)), routed to the non-streaming path. Also the path any guidance-origin ("proactive"/"workflow") tool always uses, **even when `reactive-api="STREAMING"`** — only `reactive_chat`-origin tools fold into the stream (see below). |
| `tool-action-response-received` | Connector → Element/Host (`Ql` ingress set) | The connector's `analyzeContent` call for the tool-action request above has completed (v1common.js: `participantsApi.Wa(conversationName, request)` inside the `tool-action-requested` subscription). **No nonce correlation** — unlike `analyze-content-response-received`, the response detail just echoes back the original `request` verbatim alongside the `response`; a client matches by object identity/order, not by an id. |
| `companion-reactive-stream-request` | Element → Connector (`Pl` egress set) | Shared with other companion "reactive" (next-best-action/chat) flows; carries a tool's CONFIRM action as an embedded `suggestionInput` **instead of** a discrete `tool-action-requested`, but **only** when (a) `reactive-api="STREAMING"` on `<agent-assist-companion-agent>`/`<companion-agent-container>` AND (b) the tool's derived `origin` is `"reactive_chat"` (i.e. it came from `companionSuggestion.reactiveResponse.toolCalls`, not from a persisted guidance). |
| `analyze-content-response-received` | Connector → Element/Host | **VERIFIED** (ground truth). This is where `toolCalls[]` actually arrives — nested at `payload.response.humanAgentSuggestionResults[].generateCompanionSuggestionsResponse.companionSuggestion.guidances[].toolCalls[]` **and** `...companionSuggestion.reactiveResponse.toolCalls[]`. There is no separate "tool call arrived" event; tool cards are a side effect of a suggestion response, extracted client-side by the `uU` service (breadcrumb below). |

### `tool-action-requested` detail

Traced verbatim from the run-button handler in `uU` (companion.js, the store/service behind `companion-agent-tool`):

```ts
{
  conversationName: string;               // active conversation resource name
  payload: {
    conversationId: string;               // regex-extracted from conversationName
    participantRole: "HUMAN_AGENT";
    request: {                            // an AnalyzeContentRequest (DM), serialized to plain JSON
      suggestionInput: {                  // NM — see Shapes
        action: "CONFIRM";                // KL.Jr — always CONFIRM in this bundle, see below
        answerRecord: string;             // = the tool's own toolCallInfo.toolCall.answerRecord
        parameters: Record<string, unknown> | undefined; // current (possibly user-edited) inputParameters
        sendTime: string;                 // new Date().toISOString()
      };
    };
  };
}
```

### `tool-action-response-received` detail

```ts
{
  conversationName: string;
  payload: {
    request: <the same AnalyzeContentRequest object echoed back>;
    response: <AnalyzeContentResponse>;   // same shape as analyze-content-response-received's payload.response
  };
}
```

### `companion-reactive-stream-request` detail (tool-confirm variant)

```ts
{
  streamId: string;          // `${conversationId}:streaming_reactive_companion_suggestions`
  conversationName: string;
  payload: {
    nonce: string;           // fresh UUID, generated client-side
    suggestionInput: {       // NM, same class as above, NOT nested under `request`
      action: "CONFIRM";
      answerRecord: string;
      parameters: Record<string, unknown> | undefined;
      sendTime: string;
    };
  };
}
```
READ FROM BUNDLE: how the *response* to this streamed confirm comes back (presumably via `companion-reactive-stream-chunk-received`, already in the `Ql` ingress set) was not traced in this pass — flagged in Confidence.

## Shapes

### The `toolCalls` repeated field itself

`toolCalls` is `L: wN` (repeated, element class `wN`) on **two** message classes:

- `yN` (a **guidance** — `groundingMetadata, instructionSource, knowledgeSources, suggestedAction, suggestedQueriesAndAnswers, suggestedReply, suggestedWorkflows, toolCalls, workflowState`)
- `BN` (**reactiveResponse** — `groundingMetadata, response, toolCalls`), itself hung off `CN` (**companionSuggestion** — `guidances: repeated<yN>`, `reactiveResponse: BN`)

**Critical, easy to miss: `wN` (the actual `toolCalls[]` element) has exactly ONE field.** Everything else lives one level deeper.

| Class | Field | Type | Drives |
|---|---|---|---|
| `wN` (toolCalls element) | `toolCallInfo` | message `QN` | Everything. No other field exists on this wrapper — anything else you put at this level is silently dropped by the decoder (`this.i.toolCallInfo=a.toolCallInfo` is the *only* assignment in the constructor). |
| `QN` (toolCallInfo) | `toolCall` | message `RN` | The call itself — display, params, wire state. |
| | `toolCallResult` | message `SN` | The result, once it exists. |
| `RN` (ToolCall) | `action` | enum `KL` | What action this call currently represents (see Action enum below). |
| | `answerRecord` | scalar string | **Required.** The correlation id: it is the Map key the whole tool subsystem is built around (`qU()` below), and it's what a host later sends back in `tool-action-requested`/`suggestionInput.answerRecord`. |
| | `cesApp` | scalar string (resource name) | Origin CES App reference; display only. **Not a message** — confirmed by the decoder (`tool`/`cesTool`/`cesToolset`/`cesApp` appear in `keys` but not in any `A:`/`L:` map on `RN`), overriding any assumption that these are nested objects. |
| | `cesTool` | scalar string (resource name) | Same — the tool's resource name in CES terms. |
| | `cesToolset` | scalar string (resource name) | The toolset the tool belongs to. |
| | `createTime` | scalar string (timestamp) | When the call was created. |
| | `inputParameters` | struct-like map (`ta:{...}` opaque-value annotation, same pattern as `google.protobuf.Struct`) | Rendered as the parameters list (`tool-card-parameters-list`); each entry becomes one `tool-card-parameter-item`. |
| | `state` | enum `NL` | Wire lifecycle state — see enum below. Feeds the *client-derived* render state via `sU()`. |
| | `tool` | scalar string (resource name) | The tool's own resource name (distinct from `cesTool`). |
| | `toolDisplayDetails` | scalar string | Shown as `.item-details` text on the card when expanded. |
| | `toolDisplayName` | scalar string | The card's title (`.tool-name`). Falls back to `"Unnamed Tool"` if null/absent (`tU()`: `q?.toolDisplayName ?? "Unnamed Tool"`). |
| | `triggeringInstruction` | message `kM` | The Instruction that produced this tool call (see below) — large, shared proto, mostly out of scope for "tools." |
| `SN` (ToolCallResult) | `action` | enum `KL` | Mirrors the ToolCall's action at result time. |
| | `answerRecord` | scalar string | Mirrors ToolCall's answerRecord. |
| | `cesApp` / `cesTool` / `cesToolset` | scalar strings | Same resource-name echoes as on `RN`. |
| | `content` | scalar string | The tool's rendered/display result text — becomes the card's expanded description (`tU()`'s `content`). |
| | `createTime` | scalar string (timestamp) | Result completion time. |
| | `error` | message `uQ` = `{message: string, retryable: boolean}` | Presence of a truthy `error` is what flips derived state to `"ERROR"` (`sU()`). |
| | `groundingMetadata` | message `zN` | Shared grounding proto (citations/sources) — out of scope for this doc. |
| | `rawContent` | scalar string | Raw/unformatted result payload; not read anywhere in the traced render path (`tU()` only consumes `content`). READ FROM BUNDLE, no confirmed consumer. |
| | `tool` | scalar string | Echo of the tool resource name. |
| `kM` (Instruction / triggeringInstruction) | `agentAction`, `condition`, `displayDetails`, `displayName`, `duplicateCheckResult` (msg `jM`), `instructionSource` (enum `PK`), `metadata` (struct), `silentThinking`, `systemAction`, `toolResourceMap` (struct), `triggeringEvent` (enum `QK`) | mixed | The generic guidance-engine "why this fired" record; only loosely tools-specific (`triggeringEvent` includes `TOOL_CALL_COMPLETION`, meaning one tool's completion can itself trigger another instruction/tool). Field-listed for completeness; not further decoded here. |
| `NM` (SuggestionInput — the run/confirm payload, see Events) | `action` (enum `KL`), `answerRecord` (string), `cancel` (unknown/bool-ish), `intentInput`, `parameters` (struct), `sendTime` (string), `textOverride` (string) | mixed | The wire shape sent back on Run/Rerun/Cancel/Revise. |
| `hN` (ToolResponse — request-side alt path) | `id`, `tool` (both string), `action` (enum, shared? unclear), `response` (struct) | mixed | Sits under `DM.toolResponses` (repeated), a **separate** top-level field on `AnalyzeContentRequest` alongside `suggestionInput`. **Never constructed or dispatched anywhere in either bundle** — wire-schema only, no UI producer found. See Confidence. |

### Enums

- **`NL` — ToolCall wire state** (on `RN.state`): `STATE_UNSPECIFIED`, `TRIGGERED`, `NEEDS_CONFIRMATION`. Only 3 values — there is no wire "LOADED"/"ERROR"/"NOT_LOADING"; those are computed client-side (next).
- **`KL` — Action** (on `RN.action`, `SN.action`, `NM.action`): `ACTION_UNSPECIFIED`, `CONFIRM`, `CANCEL`, `REVISE`. Docs describe all three real actions (CONFIRM/CANCEL/REVISE); **the shipped UI in this bundle only ever constructs `CONFIRM`** (`KL.Jr`) — no UI path emits `CANCEL` or `REVISE`, and there is no tool-level Reject control. The parameter editor does carry save/cancel controls, but that cancel only discards an unsaved edit; it is not a `CANCEL` action on the call (pilot real-bundle capture, 2026-09-12).
- **`OL`/`VK` — ConfirmationRequirement** (tool-*definition* level, not on the runtime `toolCalls[]` item — found on a sibling "tool config" class `fN`): `CONFIRMATION_REQUIREMENT_UNSPECIFIED`, `NOT_REQUIRED`, `REQUIRED`. Context for *why* `state=NEEDS_CONFIRMATION` exists: a tool configured `REQUIRED` presumably arrives in that wire state instead of auto-running.
- **`PL`/`WK` — SuggestionBehavior** (also on `fN`, tool-definition level): `SUGGESTION_BEHAVIOR_UNSPECIFIED`, `RETURN_FULL_RESPONSE`, `RUN_SILENTLY`.
- **`PK` — instructionSource** (on `kM.instructionSource`): `INSTRUCTION_SOURCE_UNSPECIFIED`, `GENERATOR_PROVIDED`, `SEARCH_RESULT`.
- **`QK` — triggeringEvent** (on `kM.triggeringEvent`): `TRIGGER_EVENT_UNSPECIFIED`, `END_OF_UTTERANCE`, `MANUAL_CALL`, `CUSTOMER_MESSAGE`, `AGENT_MESSAGE`, `TOOL_CALL_COMPLETION`.

### Client-derived state (`sU()`, in `uU` service) — NOT on the wire

```ts
function sU(toolCallResult, wireState, fallback) {
  if (toolCallResult?.error) return "ERROR";
  if (toolCallResult)        return "LOADED";
  if (wireState === "TRIGGERED") return "LOADING";
  return fallback ?? "NOT_LOADING";
}
```
This is the `state` every template branches on (`companion-agent-tool`'s header icon/button, `companion-agent-tool-history`'s section bucketing). Drives:

| Derived state | Header (item-status-section) | CSS class (`Jp`) | Banner (`Dp`) | Tool History bucket |
|---|---|---|---|---|
| `"ERROR"` | error icon + **Rerun** button (`data-test-id="rerun-tool-button"`, same `yU`/`AS` handler as Run) | `error` | `error-banner` | "Needs attention" |
| `"LOADING"` | `mat-spinner` | `in-progress` | none | "In progress" |
| `"LOADED"` | `check_circle` icon, no button | `completed` | `success-banner` | "Completed" |
| `"NOT_LOADING"` | **Run** button (`data-test-id="run-tool-button"`) | `not-loading` | none | **not shown** — see below |

### `origin` (`tU()`) — also derived, not on the wire

```ts
origin =
  message?.workflowState        ? "workflow"      :
  qE_entry_exists                ? "reactive_chat" :
  toolCalls_entry_from_guidance  ? "proactive"     :
                                    "unknown";
```
Drives only the header icon (`DW()`): `proactive→lightbulb_tips`, `workflow→schema`, `reactive_chat→search_spark`, default→`build`. Also decides which *action-dispatch* path Run/Rerun takes (`AS()`: `origin === "reactive_chat"` → respect `reactive-api` (STREAMING fold-in possible); anything else → always plain `tool-action-requested`).

### The lookup: how a `toolId` becomes a rendered card

`companion-agent-tool` (`NU`) takes exactly one meaningful input, `toolId` (a plain string = an `answerRecord`), and does `tool = fc.hk().get(toolId)`. `hk()` (in service `uU`) is a single computed `Map<answerRecord, ViewModel>` shared by **every** tool card and by the Tool History tab, built like this:

```js
// keys into the map — THROWS if toolCallInfo.toolCall.answerRecord is missing
function qU(toolCallsElement) {
  const ar = toolCallsElement.toolCallInfo?.toolCall?.answerRecord;
  return Gc(ar, "Answer record for suggestions is required"); // Gc = hard assert, throws
}
const byId = new Map(
  allMessages.flatMap(extractGuidances).flatMap(g => g.toolCalls ?? [])
             .map(t => [qU(t), t])
);
```
`Gc` is a generic "assert exists" helper (`Gc(a,b)`: throws `"Guard exists failed: ..."` if `a` is null/undefined). Because `hk()` is one shared `computed()` read by every `companion-agent-tool` instance and by `companion-agent-tool-history`, **a single malformed `toolCalls[]` entry anywhere in the conversation (missing the nested `answerRecord`) throws when *any* consumer reads the map**, not just for that one entry.

## What you can push

**You control:** where a `toolCalls[]` array lives (a guidance vs. `reactiveResponse`), and every field inside `toolCallInfo.toolCall` / `toolCallInfo.toolCallResult` per the Shapes table above, delivered inside `analyze-content-response-received`.

**You do NOT control directly:**
- Which surface a tool call shows on beyond the guidance-vs-reactiveResponse placement — inline card vs. Tool History membership is 100% derived client-side from `state`/`origin`, not from any flag you set.
- The header icon — purely a function of computed `origin`.
- Whether Tool History shows an offered-but-never-run tool — it can't. `companion-agent-tool-history` (`GW.WU()`) only buckets items whose derived state is `ERROR`/`LOADING`/`LOADED`; a tool sitting at `NOT_LOADING` (no wire `state`, no `toolCallResult`) is simply excluded from all three history sections, even though the identical view-model renders fine as an inline card on its suggestion.
- What a user-edited parameter value looks like server-side — edits made in the (editable, pre-run) parameter list are held in a separate client-only override slot keyed by `answerRecord`, merged on top of your pushed `inputParameters` only at the moment Run/Rerun fires; you only ever see the edited values in the resulting `tool-action-requested`/`suggestionInput.parameters`, never as a standalone event. The shipped editor is a single-line input and its per-parameter edit controls appear only on hover or keyboard focus (pilot real-bundle capture, 2026-09-12).
- Cancel/Revise/Reject — no UI path emits a Cancel or Revise action in this bundle (only CONFIRM), and there is no Reject control at all; the edit affordance's cancel merely drops an unsaved edit.

### The minimal shape to make a tool card mount — TRACED, this is the headline finding

```js
// The absolute floor. Anything less than the nested answerRecord throws inside
// the shared hk() Map and NO tool card (inline or history) renders for ANY
// tool call in the conversation, not just this one.
{
  toolCallInfo: {
    toolCall: {
      answerRecord: "projects/acme-payer/locations/global/answerRecords/ar-000001"
    }
  }
}
```

This traces the exact failure the live test hit: pushing `toolCalls: [{ toolDisplayName, toolDisplayDetails, action, state }]` at the **top level** put those fields on `wN` (the `toolCalls[]` wrapper), which only ever reads `.toolCallInfo` — the other four fields are simply never copied anywhere and vanish. With `toolCallInfo` absent, `qU()`'s `toolCallInfo?.toolCall?.answerRecord` is `undefined`, `Gc(undefined, ...)` throws, `hk()` throws for the whole conversation's tool map, and `companion-agent-tool`'s template (`Cq((c=b.tool())?0:-1,c)` — only renders if `tool()` is truthy) never gets a value to render from. That fully explains "did not cause `companion-agent-tool`/`companion-agent-tool-history` to mount."

With just the minimal shape above (and nothing else), what actually renders:
- Title: `"Unnamed Tool"` (fallback, since `toolDisplayName` is absent)
- State: `"NOT_LOADING"` (fallback in `sU()`, since neither `toolCallResult` nor a `TRIGGERED` wire `state` is present) → plain **Run** button, no spinner, no banner
- Parameters list: empty/hidden (`inputParameters` absent → `[]`)
- Tool History tab: **will not show this item** (NOT_LOADING is excluded from all three buckets)

To get something that looks like a real card, add at minimum `toolDisplayName` (and usually `state: "TRIGGERED"` or a populated `toolCallResult` so it isn't sitting in NOT_LOADING/Unnamed).

## Fully populated example

A healthcare-payer scenario: a companion guidance suggests running a member eligibility & deductible check, already `NEEDS_CONFIRMATION`, with a full set of input parameters and a `triggeringInstruction`. Every field on every class in the Shapes table is populated. This is what a host/backend would push as an `analyze-content-response-received` `CustomEvent` on `window._uiModuleEventTarget`.

```js
const conversationName =
  "projects/acme-payer/locations/global/conversations/conv-88213";

window._uiModuleEventTarget.dispatchEvent(new CustomEvent("analyze-content-response-received", {
  detail: {
    conversationName,
    payload: {
      nonce: "nonce-eligibility-req-001", // must match the pending analyze-content-requested's nonce
      response: {
        message: {
          name: `${conversationName}/messages/msg-04821`,
          createTime: "2026-09-02T18:04:12.000Z"
        },
        humanAgentSuggestionResults: [
          {
            generateCompanionSuggestionsResponse: {
              answerRecord: "projects/acme-payer/locations/global/answerRecords/ar-eligibility-001",
              companionSuggestion: {
                // --- guidance-origin tool call ("proactive") ---
                guidances: [
                  {
                    instructionSource: "GENERATOR_PROVIDED",
                    workflowState: null, // absent -> origin resolves to "proactive", not "workflow"
                    toolCalls: [
                      {
                        // wN — the ONLY field this wrapper has
                        toolCallInfo: {
                          // QN
                          toolCall: {
                            // RN — every field populated
                            tool: "projects/acme-payer/locations/global/tools/member-eligibility-lookup",
                            cesTool: "projects/acme-payer/locations/global/agents/care-navigator/tools/member-eligibility-lookup",
                            cesToolset: "projects/acme-payer/locations/global/agents/care-navigator/toolsets/benefits-toolset",
                            cesApp: "projects/acme-payer/locations/global/agents/care-navigator",
                            toolDisplayName: "Check Member Eligibility & Deductible",
                            toolDisplayDetails: "Looks up active coverage, plan tier, and year-to-date deductible progress for the member as of the service date.",
                            action: "CONFIRM",
                            state: "NEEDS_CONFIRMATION",
                            createTime: "2026-09-02T18:04:10.500Z",
                            answerRecord: "projects/acme-payer/locations/global/answerRecords/ar-eligibility-001",
                            inputParameters: {
                              memberId: "MBR-88213045",
                              planId: "PPO-GOLD-2026",
                              serviceDate: "2026-09-02",
                              deductibleType: "INDIVIDUAL",
                              includeOutOfNetwork: false,
                              renderingProviderNpi: "1932584710"
                            },
                            triggeringInstruction: {
                              // kM
                              displayName: "Verify eligibility before quoting cost share",
                              displayDetails: "Run an eligibility lookup whenever the member or agent asks about a copay, deductible, or active coverage status.",
                              condition: "customer_intent == \"check_coverage_or_cost_share\"",
                              agentAction: null,
                              systemAction: null,
                              metadata: { promptVersion: "care-navigator-v14", riskTier: "standard" },
                              duplicateCheckResult: null,
                              silentThinking: false,
                              triggeringEvent: "CUSTOMER_MESSAGE",
                              instructionSource: "GENERATOR_PROVIDED",
                              toolResourceMap: { "member-eligibility-lookup": "benefits-toolset" }
                            }
                          },
                          // toolCallResult intentionally null: state is NEEDS_CONFIRMATION,
                          // the tool has not run yet.
                          toolCallResult: null
                        }
                      }
                    ]
                  }
                ],
                // --- reactiveResponse-origin tool call ("reactive_chat"), already completed ---
                reactiveResponse: {
                  groundingMetadata: null,
                  response: "I ran the pharmacy claim lookup you asked for — see the details below.",
                  toolCalls: [
                    {
                      toolCallInfo: {
                        toolCall: {
                          tool: "projects/acme-payer/locations/global/tools/pharmacy-claim-lookup",
                          cesTool: "projects/acme-payer/locations/global/agents/care-navigator/tools/pharmacy-claim-lookup",
                          cesToolset: "projects/acme-payer/locations/global/agents/care-navigator/toolsets/claims-toolset",
                          cesApp: "projects/acme-payer/locations/global/agents/care-navigator",
                          toolDisplayName: "Look Up Recent Pharmacy Claim",
                          toolDisplayDetails: "Retrieves the most recent pharmacy claim for the member, including days supply and remaining refills.",
                          action: "CONFIRM",
                          state: "TRIGGERED",
                          createTime: "2026-09-02T18:05:40.100Z",
                          answerRecord: "projects/acme-payer/locations/global/answerRecords/ar-eligibility-001",
                          inputParameters: {
                            memberId: "MBR-88213045",
                            ndcCode: "00071-0155-23",
                            lookbackDays: 90
                          },
                          triggeringInstruction: null
                        },
                        toolCallResult: {
                          // SN — every field populated
                          tool: "projects/acme-payer/locations/global/tools/pharmacy-claim-lookup",
                          cesTool: "projects/acme-payer/locations/global/agents/care-navigator/tools/pharmacy-claim-lookup",
                          cesToolset: "projects/acme-payer/locations/global/agents/care-navigator/toolsets/claims-toolset",
                          cesApp: "projects/acme-payer/locations/global/agents/care-navigator",
                          action: "CONFIRM",
                          answerRecord: "projects/acme-payer/locations/global/answerRecords/ar-eligibility-001",
                          createTime: "2026-09-02T18:05:41.900Z",
                          content: "Last fill: Atorvastatin 20mg, filled 2026-08-14, 90-day supply, 2 refills remaining.",
                          rawContent: "{\"ndc\":\"00071-0155-23\",\"fillDate\":\"2026-08-14\",\"daysSupply\":90,\"refillsRemaining\":2}",
                          error: null,
                          groundingMetadata: null
                        }
                      }
                    }
                  ]
                }
              }
            }
          }
        ]
      }
    }
  }
}));
```

Running (confirming) the first tool from its card fires:

```js
window._uiModuleEventTarget.dispatchEvent(new CustomEvent("tool-action-requested", {
  detail: {
    conversationName,
    payload: {
      conversationId: "conv-88213",
      participantRole: "HUMAN_AGENT",
      request: {
        suggestionInput: {
          action: "CONFIRM",
          answerRecord: "projects/acme-payer/locations/global/answerRecords/ar-eligibility-001",
          parameters: {
            memberId: "MBR-88213045",
            planId: "PPO-GOLD-2026",
            serviceDate: "2026-09-02",
            deductibleType: "INDIVIDUAL",
            includeOutOfNetwork: false,
            renderingProviderNpi: "1932584710"
          },
          sendTime: "2026-09-02T18:04:22.000Z"
        }
      }
    }
  }
}));
```

...which a host/connector answers with:

```js
window._uiModuleEventTarget.dispatchEvent(new CustomEvent("tool-action-response-received", {
  detail: {
    conversationName,
    payload: {
      request: { /* the exact request object above, echoed back */ },
      response: {
        // AnalyzeContentResponse — same envelope as analyze-content-response-received,
        // now carrying an updated toolCallResult (state effectively LOADED once
        // toolCallResult is present) for answerRecord ar-eligibility-001.
      }
    }
  }
}));
```

## Confidence

**VERIFIED** (given as ground truth in the task, not re-derived here):
- Bus is `window._uiModuleEventTarget`.
- `analyze-content-response-received` detail shape and nonce-correlation with `analyze-content-requested`.
- Suggestion path down to `companionSuggestion.{guidances[], reactiveResponse}`.
- `toolCalls` is repeated and appears on both a guidance and `reactiveResponse`.

**READ FROM BUNDLE / TRACED** (walked the actual minified source, high confidence):
- `wN` (toolCalls element) has exactly one field, `toolCallInfo` — confirmed by its constructor (`this.i.toolCallInfo=a.toolCallInfo==null?null:a.toolCallInfo`, no other assignment) and its `.l()` decode schema (`keys:["toolCallInfo"]`).
- `QN.{toolCall, toolCallResult}`, `RN` (ToolCall) and `SN` (ToolCallResult) full field lists, both read directly from their `.l()` decoder schemas.
- `tool`/`cesTool`/`cesToolset`/`cesApp` are **scalar strings**, not nested messages — confirmed because they appear in `keys` but in neither the `L:` nor `A:` map of `RN.l()`/`SN.l()` (per the stated decoder key: in `keys` but neither `L:` nor `A:` = scalar). This corrects an assumption in the task's established facts, which listed them alongside the message-typed fields without distinguishing.
- `NL` (ToolCall wire state: STATE_UNSPECIFIED/TRIGGERED/NEEDS_CONFIRMATION) and `KL` (Action: ACTION_UNSPECIFIED/CONFIRM/CANCEL/REVISE) enum values, read from their literal object definitions.
- **The client-derived state machine** (`sU()`) and **origin classifier** (`tU()`'s origin ternary), both fully read and reproduced verbatim above, including the exact precedence order (error > result-present > TRIGGERED > fallback).
- **`tool-action-requested`/`tool-action-response-received`/`companion-reactive-stream-request` (tool-confirm variant) detail shapes** — read directly from the dispatch call sites in `uU`'s service definition (companion.js) and the subscription/re-dispatch in v1common.js.
- **The minimal-render shape and why the live test's shape failed** — this is fully traced, not inferred: `qU()`'s `Gc(...)` assertion throwing on a missing `toolCallInfo.toolCall.answerRecord`, `hk()` being one shared computed Map that every tool-rendering component reads, and `companion-agent-tool`'s template gate (`tool()` must be truthy) are all read directly from source. What is *not* independently re-verified live in this pass is the exact downstream Angular error-propagation behavior (whether a throwing `computed()` merely blanks that one component vs. surfaces a console error vs. anything more disruptive) — the code-level cause-and-effect is traced with high confidence; the precise on-screen failure mode is INFERRED from Angular signals' normal throw-on-read semantics, consistent with (and explaining) the reported "did not mount" result.
- **Tool History bucketing excludes NOT_LOADING items** — read directly from `GW.WU()` (`companion-agent-tool-history`), which only pushes into the ERROR/LOADING/LOADED arrays.
- Run/Rerun always send `action: "CONFIRM"` — confirmed by grepping every use of the `KL` enum members in both bundles; `CANCEL`/`REVISE` exist only in the enum literal, never referenced by any handler.
- `tool-card-parameter-item` is not a distinct component — it's the existing `companion-agent-entity` element reused with different `data-test-id` attributes for the editable vs. read-only variants; its `valueChange` routes through `fc.KV(toolId, paramName, coercedValue)`, which writes into a separate client-side override map (`Vn`) merged into `inputParameters` only at Run/Rerun time.

**INFERRED / not fully traced in this pass:**
- The exact `answerRecord` resource-name **format** (`.../answerRecords/{id}`) is general Agent Assist API convention, not something found literally in either bundle (no such string constant/regex exists in the traced code — it's treated as an opaque string end-to-end).
- How a response to the STREAMING tool-confirm fold-in (`companion-reactive-stream-request`) comes back — presumably via the existing `companion-reactive-stream-chunk-received` event, but this was not traced call-site-by-call-site in this pass.
- `hN`/`QM` (`ToolResponse`/the `AnalyzeContentRequest.toolResponses` field) is a real field in the wire schema but has **zero** construction or dispatch sites in either bundle — flagged as schema-only, presumed either unused by this UI version or reserved for a different (non-companion) caller.
- `SN.rawContent` has a decoder schema but no confirmed template consumer in the traced render path (`tU()` only reads `.content`) — likely used elsewhere (e.g. a "view raw" affordance not present in this bundle) but not confirmed.
- `triggeringInstruction` (`kM`) field list is complete per its decoder, but its sub-fields (`agentAction`, `systemAction`, `duplicateCheckResult`) were not expanded further — this class is shared, generic guidance-engine plumbing well outside the "tools" domain boundary of this task.
