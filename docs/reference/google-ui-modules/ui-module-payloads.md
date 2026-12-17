---
type: Reference
description: The AnalyzeContent response shapes the Companion Agent UI module reads, and the minimum each surface needs before it will render.
---

# Companion Agent UI module payloads

What to put on the wire so the `<agent-assist-companion-agent>` element draws something.
Every shape here was traced from `v1/companion_agent.js`; none of it is published API, and
the minified class identifiers behind it change on every Google build.

The governing rule: the deserialiser copies only the fields a class declares and discards
the rest silently. A misspelled or invented field is not an error — it vanishes and the
component renders empty.

## Where suggestions live

```
response.humanAgentSuggestionResults[]
  .generateCompanionSuggestionsResponse
    .answerRecord           required, non-empty, checked before content is read
    .companionSuggestion
      .guidances[]          proactive — the Next best action card
      .reactiveResponse     the chat answer
```

## Minimums

| Surface | Minimum that renders |
| :--- | :--- |
| Next best action card | `instructionSource.displayName` (the heading) plus `suggestedAction` |
| Suggested reply chip | `suggestedReply` — a scalar string |
| Tool card | `toolCall.state: "NEEDS_CONFIRMATION"` and a nested `toolCall.answerRecord` |
| Completed tool | the above, plus `toolCallResult.content` |
| Failed tool | same as the tool card row, plus `toolCallResult.error` — but `toolCall.state` must be `NEEDS_CONFIRMATION`, not `TRIGGERED` |
| Workflow panel + stepper | `workflowState.state: "RUNNING"` and a non-empty `steps[]` |
| Step name | `steps[].details.title` — a step carries no id or title of its own |
| Reactive answer | `reactiveResponse.response`, correlated by nonce to a request carrying `textInput.companionQuery` |
| Citation | `groundingMetadata.groundingChunks[].web {title, uri}` |

> ✅ Verified 2026-09-03 — each row above rendered live in a React host; rows omitted from
> the payload rendered nothing rather than erroring.

## Current Replay caveats (2026-09-07)

The full declared shape is larger than the current module's rendered surface.
In the compiled Replay probe, guidance `knowledgeSources` and
`suggestedQueriesAndAnswers` remain host supplements; their absence from the NBA
template is traced in [proactive-guidance.md](proactive-guidance.md#guidance-breadcrumb-yn).
Workflow `stepVariables` renders when paired with matching step IDs and
information-collection variable declarations; Replay disables its Edit controls.
Older reactive answers collapse their **Sources** list by default, and the
Sources control reopens it with mouse or keyboard without changing playback.

Nested `reactiveResponse.toolCalls` is decoded but did not populate chat or Tool
history through the current Replay `ANALYZE_CONTENT` bridge. Sending the same
execution as proactive instead produces a misleading proactive icon. Replay
therefore preserves the answer association in a labeled host tool supplement.
See [the current tools verification](tools.md#current-replay-rendering-verification-2026-09-07)
for asset hashes, the exact scope of this observation, and the browser harness.
These authored UI probes do not establish provider emission or execution behavior.

## Guidance fields

Nine, and the scalar/message distinction matters more than the names suggest.

| Field | Type |
| :--- | :--- |
| `suggestedAction` | ⚠️ **scalar string** |
| `suggestedReply` | ⚠️ **scalar string** |
| `instructionSource` | message — `{displayName, displayDetails, condition, actions[], metadata, triggerEvent}` |
| `workflowState` | message |
| `groundingMetadata` | message |
| `knowledgeSources` | repeated — `{knowledgeArticleTitle, knowledgeArticleUrl, knowledgeSnippet}` |
| `suggestedQueriesAndAnswers` | repeated — `{query, answer}` |
| `suggestedWorkflows` | repeated — `{workflow, displayName, description}` |
| `toolCalls` | repeated — ⚠️ **one field only, `toolCallInfo`** |

⚠️ **`suggestedReply` and `suggestedAction` are strings.** Passing the obvious
`{text: "..."}` renders `[object Object]`.

## Enums

```
toolCall.state          STATE_UNSPECIFIED | TRIGGERED | NEEDS_CONFIRMATION
confirmationRequirement CONFIRMATION_REQUIREMENT_UNSPECIFIED | NOT_REQUIRED | REQUIRED
suggestionBehavior      SUGGESTION_BEHAVIOR_UNSPECIFIED | RETURN_FULL_RESPONSE | RUN_SILENTLY
triggerEvent            TRIGGER_EVENT_UNSPECIFIED | CUSTOMER_MESSAGE | AGENT_MESSAGE |
                        END_OF_UTTERANCE | MANUAL_CALL | TOOL_CALL_COMPLETION
disabledFeatures        AGENT_COACHING | COMPANION_AGENT | CONVERSATION_SUMMARIZATION |
                        DIALOGFLOW_ASSIST | KNOWLEDGE_ASSIST | KNOWLEDGE_ASSIST_V2 |
                        KNOWLEDGE_SEARCH | LIVE_TRANSLATION |
                        PROACTIVE_GENERATIVE_KNOWLEDGE_ASSIST | SMART_REPLY | TOOL
```

⚠️ **There is no completed or success state on a tool call.** A finished tool is expressed
by attaching `toolCallResult`, not by setting a state.

✅ Confirmed — the provider-schema answer A1, citing `generator.proto` (`ToolCallInfo`,
`ToolCall`, `ToolCallResult`) and `participant.proto` directly. This is intentional, not
incidental: `ToolCall.state` represents only the confirmation gate
(`STATE_UNSPECIFIED | TRIGGERED | NEEDS_CONFIRMATION`, field 7) and by design has no
`COMPLETED` value; execution outcome is carried exclusively by `ToolCallResult`'s `oneof
result` (`error`, `raw_content`, or `content`). A tool that ran automatically server-side
(e.g. an eligibility check fired on a `customer_joined` event, no agent click) is delivered
as `ToolCallInfo{toolCall, toolCallResult}` in one message; the presence of `toolCallResult`
is what renders it as done. `companion-kit`'s own `normalizeToolExecution` already
implements this derivation for ingesting real backend data — see
`middleware/client/src/core/reducer.ts`, which cites this same A1.

✅ **Verified 2026-09-03.** The error branch renders — `toolCallResult.error` produces
`class="error tool-item"`, an "Error" label, the message text, and a **Rerun** button in
place of Run. The earlier "unconfirmed" note above was testing the wrong `toolCall.state`:
`TRIGGERED` never mounts an error card (or a success one); `NEEDS_CONFIRMATION` mounts
both. The earlier provider-schema answer A7 also states `TRIGGERED` works and gives a worked example using
a `displayName` field this class does not have (`toolDisplayName` is the real field, per
`shape-reference.md`, parsed from the bundle's own declaration) — that exact example was
tested verbatim and does not mount either. Corrected in a reply on A7.

## The response envelope

```js
// analyze-content-response-received
detail = { conversationName, payload: { nonce, response } }
```

⚠️ **Not `{response}`.** The nonce correlates to a pending `analyze-content-requested`; a
response with no nonce is appended as a fresh entry rather than dropped.

## What the element never renders

Present in the shared Agent Assist protobuf, absent from everything reachable from
`companionSuggestion` — 45 classes, 104 fields, none of them these:

- sentiment — `Message.sentimentAnalysis` decodes, nothing draws it
- translation — `translationSuggestion` belongs to other UI modules
- any status or error surface for a *proactive suggestion* — failures there are silent
  by design, per the paired-programming session (2026-09-03); not confirmed against
  a provider-schema answer
- risk level on an approval — the only confirmation primitive is a boolean-ish tool state

Failed-tool cards are supported. The earlier absence report tested
`TRIGGERED`; the later live correction above and
the 2026-09-03 entry in `.adlc/findings.md` establish that `NEEDS_CONFIRMATION` plus
`toolCallResult.error` renders the error card. Replay keeps its Rerun action
disabled unless a separate recorded action is explicitly supported.

## Gotchas

**Symptom:** a tool card never appears despite plausible-looking fields.
**Cause:** the `toolCalls[]` element class declares exactly one field, `toolCallInfo`.
Top-level `toolDisplayName`, `action` and `state` are dropped by the decoder.
**Fix:** nest everything under `toolCallInfo.toolCall`.

**Symptom:** a whole suggestion is ignored.
**Cause:** `generateCompanionSuggestionsResponse.answerRecord` is missing. It is checked
before any content is read, and tool rendering asserts on its own nested copy.
**Fix:** set a distinct non-empty id per suggestion. Nothing needs to exist behind it, but
two cards sharing one id collide in the module's internal map.

📎 Per paired-programming session, 2026-09-03 — not yet independently verified. Whether a
fake id stays safe depends on what's behind `apiConfig.customApiEndpoint`. The client and
module only ever treat it as an opaque key. If a proxy terminates
`patch-answer-record-requested` itself (recording feedback into its own store), a synthetic
id is fine indefinitely. If it forwards the call through to Dialogflow's real
`answerRecords.patch`, the resource-name format is validated server-side and a fake id
404s.

**Symptom:** steps render as "Untitled step".
**Cause:** a step has no `stepId` or title field. Identity and both display lines live under
`details {id, title, subtitle}`.
**Fix:** populate `steps[].details`.

## Related
- [ui-module-integration.md](ui-module-integration.md) — the connector and bus these payloads travel over.
- [ui-module-triggering.md](ui-module-triggering.md) — what causes a response to be produced at all.
- [proactive-guidance.md](proactive-guidance.md) — the Next best action card in full.
