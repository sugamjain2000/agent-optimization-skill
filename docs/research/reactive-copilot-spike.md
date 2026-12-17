# Reactive-only copilot — spike findings

Can Agent Assist's **reactive** Companion Agent stand on its own as an embedded
copilot — a chat window in a customer's own console, no caller, no live
conversation, no proactive guidance?

**Yes** — it holds a real multi-turn thread, runs tools, and answers in 2-7
seconds. Two things nobody had written down decide whether it works at all: the
answer does not come back on the call you make (it arrives on the conversation
profile's Pub/Sub topic), and durable facts have to go in the conversation
transcript rather than in a chat turn.

Everything below was reproduced live on 2026-09-04 against the `2` twin stack in
`losoya-demo-1`. The live Optum pilot was not modified. Scripts are in
[`docs/research/reactive-companion/`](reactive-companion) — one file per
experiment, named for the finding it settled.

---

## The correction that reframes the product

The brief for this spike listed as already proven:

> The reactive answer returns INLINE in that same response, at
> `companionSuggestion.reactiveResponse.response` […] No Pub/Sub needed for
> reactive — that is only required for proactive guidance and its tool calls.

That is wrong, and it is the reason reactive looked broken.

| | What actually happens |
|---|---|
| `analyzeContent` response body | `humanAgentSuggestionResults[0].generateCompanionSuggestionsResponse` with a real `answerRecord` and `companionSuggestion: {}` — **always empty, on every reactive call, in every configuration tested** |
| The answer | Published to `humanAgentAssistantConfig.notificationConfig.topic`, in a message whose `generateCompanionSuggestionsResponse.answerRecord` **equals the one returned inline** |

The inline response is a *receipt*. The `answerRecord` is the correlation key.
`e4b_capture.py` holds one query with both halves side by side.

Two consequences follow immediately, and both are load-bearing for a product:

- **A conversation profile with no notification topic silently loses every
  reactive answer.** It returns 200, an answerRecord, and nothing else — no
  error anywhere. Profile 3 was created without notification config and behaved
  exactly like the "broken" pilot profile until a topic was attached
  (`e2b_notools_reactive.py` → `e5_notools_with_topic.py`, same companion, same
  query, the only change being the topic).
- **An embedded copilot needs an ingress for suggestions**: a push endpoint, or
  a streaming pull inside the backend. This is not optional plumbing you can
  defer — without it the product has no answers at all.

### The blocker was misdiagnosed too

The repo recorded, as proven root cause, that reactive returned nothing because
the companion's tools were failing against the pilot's Cloud Run service, and
that a reactive agent with no successful tool results "emits nothing."

Stripping every tool off a companion (`e2_create_notools.py`) produced *exactly
the same empty inline response*. Once the same companion had a topic to publish
to, it answered normally with no tools at all. Tool failure was never the cause
of the empty body; the empty body is what a reactive response looks like.

---

## The seven questions

### 1 · Does a conversation with only a HUMAN_AGENT participant work?

**Yes.** No END_USER participant, no caller turn, nothing seeded.
`e1_human_only.py` ran three shapes — HUMAN_AGENT only; both participants with
no caller turn; both with a caller turn — and all three behaved identically:
HTTP 200, a message resource, an answerRecord. The platform does not require a
second participant, and creating one changes nothing.

For a copilot: create the conversation, create one HUMAN_AGENT participant, and
talk. That is the whole session setup.

### 2 · Does context carry across reactive turns?

**Yes, and it holds deep — but a fact stated in a chat turn is not reliably
retained, while a fact written to the transcript always is.** This is the
finding the product rests on, and it took four experiments to state honestly.

**Depth is not the problem.** Two nine-turn threads (`e16_context_reliability.py`)
recalled a fact from turn 1 at turns 2, 5, 8 and 9 — verbatim, including "What
was the first thing I told you?" — and interleaving ungroundable questions that
made the model emit junk did not disturb it. Dependent follow-ups work the same
way: "Make it shorter" shortens the previous answer without restating the
subject.

**The failure mode is a refusal, and it is permanent for that thread.** Across
20 threads that stated a fact and then asked for it back:

| Opener | Recall |
|---|---|
| "Remember this: my desk code is HALIBUT-77…" | 1 / 7 |
| "My desk code is HALIBUT-77…" (plain statement) | 9 / 13 |

All 11 misses were preceded by a refusal; none of the 9 hits were.

Every miss shares one signature: the copilot's answer to the stating turn was a
refusal — *"I cannot process this information"*, *"I cannot store or remember
this information"* — after which it insists it retains nothing and never
recovers. Asking again returns a byte-identical refusal (0/2 recovered), and a
5-second gap changes nothing (3/4 at 0s, 3/4 at 5s, `e18_recall_race.py`), so
this is not a commit race. When the same turn draws a neutral answer — *"[no
output]"*, *"This is a statement, not a question"* — recall is reliable. The
imperative form reliably triggers the refusal, and the refusal reliably costs
you the fact. It is the copilot's own words in its context that turn it amnesiac,
and the guidance prompt shapes those words: this companion is told its job is to
assist a call, so a statement with no question in it reads as out of scope.

**The transcript does not have this problem.** In the same threads where a
chat-turn fact was refused and lost, a fact written into the conversation
transcript as a message was recalled **3 / 3** (`e19_transcript_vs_chat.py`):

```
#1  chat-turn fact: LOST   transcript fact: HIT
    chat:       I cannot find information about your desk code.
    transcript: Devin Okafor is the analyst on case CASE-90210.
```

So: **anything the copilot must not forget goes in the transcript, not in a chat
turn.** Chat turns carry the conversation; the transcript carries the facts.

**Where that memory lives is not readable.** `messages.list` on a thread the
companion demonstrably remembers returns **0 messages** (`e7_transcript.py`) —
reactive turns are not persisted as messages, and seeded transcript messages are
the only thing there. The reactive thread is server-side state keyed by the
conversation. A host cannot read it back, rebuild it after a reload, or render
history from Google; the host must keep its own copy of the thread for display.

### 3 · Knowledge: `dataStoreAgent` or a CES tool?

**A CES tool. `guidanceSkillConfig.dataStoreAgent` does not reach the reactive
agent at all.**

Pointing a tools-free companion at a real `us` data-store agent
(`e9_datastore_agent.py`, `Optum Financial KB Agent`) and asking a knowledge
question produced no tool call, no `groundingMetadata`, and this as the answer
text:

```
<tool_code>
print(search_kb(query="HSA claim documentation requirements"))
print(search_web(query="HSA claim documentation requirements"))
</tool_code>
```

The model wanted a search tool, had none, and emitted a raw tool-call block as
prose. With no `dataStoreAgent` at all the same query produced the same class of
leak (`<tool_calls>search_kb(…)`), which is the tell: the field is accepted,
persists through a GET, and changes nothing on this path. It configures the
proactive guidance skill.

By contrast the CES search tool **does** run reactively. The pilot's
`optum_financial_policy_search` fired on a reactive turn with a rewritten query
and returned a result (`{}` — an empty corpus, not an error):

```json
"toolCall": { "toolDisplayName": "optum_financial_policy_search",
              "inputParameters": { "query": "What documentation does a member need…",
                                   "rewrittenQueries": ["HSA claim documentation requirements"] } }
```

So "they connect their data stores" means **a CES app with a data-store search
tool, marked `reactiveEnabled`** — not the knowledge field on the companion.

### 4 · Can tools get things done reactively?

**Yes, including the confirmation loop.** `reactiveEnabled` on `cesToolSpecs` is
real and honoured. Three behaviours, all observed:

- **Fetch** — `get_member_context` executed server-side and returned its result
  (an `INVALID_REQUEST` error, because it runs against the pilot's service which
  does not own our conversations) (`e10_reactive_tools.py`).
- **Propose** — `order_new_card`, whose `confirmationRequirement` is `REQUIRED`,
  came back on a reactive turn as `state: NEEDS_CONFIRMATION` with the parameter
  extracted, and the answer text said so (`e11_lifecycle.py`).
- **Execute** — posting `suggestionInput: {action: "CONFIRM", answerRecord,
  parameters}` to `participants:analyzeContent` returned `200 {}` in 1.1s, and
  the tool ran, publishing its result to the feed (`e12_confirm_gate.py`):

  ```json
  "toolCallResult": { "content": "{\"result\":{\"member_id\":\"AB-12345\",
    \"status\":\"preview\",\"schema_version\":\"order_new_card_preview_v1\"}}" }
  ```

  The confirm response body is `{}`; the outcome only appears on the feed. Note
  this is the platform gate working — our own `POST /api/v1/kit/gate` returning
  `501` is a gap in this repo, not a missing platform capability.

**Two failure modes worth designing against, both seen live:**

- A failed tool result can surface as a confident invention. `get_member_context`
  returned `INVALID_REQUEST`; the copilot told the agent *"The member ID
  M-4471982 is not in the correct format. Please provide the member ID in the
  format AB-12345."* — a rule that does not exist. A later run of the same lookup
  reported the error plainly ("the system returned an error"), so this is a risk,
  not a constant.
- After a `NEEDS_CONFIRMATION` proposal, a follow-up turn ("please order it")
  produced *"The replacement card has been ordered…"* **with no tool call
  attached**. The copilot claimed an action it never took. Any host that renders
  answer text without checking `toolCalls` will show that claim to a user.

### 5 · Latency and feel

**2–7 seconds, and the widget's two `reactive-api` modes are not the axis that
matters.** Measured against Pub/Sub `publishTime`, not wall-clock polling
(`e14_latency.py`, `e15_latency_tools.py`):

| Query | `analyzeContent` returned | Answer published |
|---|---|---|
| Simple drafting, no tools | 1.69s | +1.75s |
| Follow-up, no tools | 1.83s | +1.90s |
| Recall over 3 turns, no tools | 4.99s | +5.06s |
| One CES tool call (member lookup) | 4.23s | +4.28s |
| One CES search tool | 7.12s | +7.17s |

The synchronous call blocks for the whole generation and *then* returns an empty
suggestion: publish time trails the HTTP response by ~50ms every time. The work
is done when your call returns — the answer just isn't in it.

⚠️ **The first version of this harness reported 22–29s for every one of these.**
That number was an artifact: a Pub/Sub `pull` long-polls, so a drain loop that
keeps pulling until empty pays a ~20s stall on its final call. Any timing in the
earlier capture files (`context-transcript.json`, `long-thread.json`,
`reactive-tools.json`) carries that inflation. The corrected numbers above come
from the server's own `publishTime`.

On the two widget modes: `ANALYZE_CONTENT` is the path measured here.
`STREAMING` does not talk to Dialogflow at all — the connector emits a Socket.IO
`stream-request` with `method: "streaming_reactive_companion_suggestions"` to a
**notifier server the customer hosts**, and receives `responseChunk` deltas plus
a `reactiveModeFinalResponse`. It buys token streaming and a working cancel
button; it costs you a second service. At 2–7s to a complete answer,
`ANALYZE_CONTENT` plus a push endpoint is a real chat feel already.

### 6 · Can Google's widget be reduced to its chat half?

**No.** `disabled-features` is not the lever it looks like.

Mounted live, twice, side by side — one plain, one with all ten non-fatal enum
values set (`ui-probe.html`, driven purely off `window._uiModuleEventTarget`):

```
disabled-features="CONVERSATION_SUMMARIZATION,TOOL,AGENT_COACHING,KNOWLEDGE_ASSIST,
  KNOWLEDGE_ASSIST_V2,KNOWLEDGE_SEARCH,LIVE_TRANSLATION,
  PROACTIVE_GENERATIVE_KNOWLEDGE_ASSIST,SMART_REPLY,DIALOGFLOW_ASSIST"
```

Both rendered identically: the **"Next best action" proactive panel** on top
(reading "No suggestions yet" forever in a copilot with no caller), and the
reactive shell below with **three tabs — Your assistant, Tool history,
Settings**. The bundle explains why: the tab list is filtered by
`QW.filter(b => b.id === "summarize" ? zT() : true)` — *only* `summarize` is
gated. Tool history and Settings have no gate, and the proactive panel is
outside the tab list entirely. Summary was absent from **both** cells here, which
makes the point twice over: that tab is gated by the conversation profile's own
capabilities, not by the attribute either. The one value that removes the chat,
`COMPANION_AGENT`, removes everything.

The root element accepts exactly three inputs: `channel`, `reactive-api`,
`disabled-features`. There is no `conversation-name` attribute — the conversation
arrives over the bus (`active-conversation-selected`, then
`conversation-initialized`), which the probe page does by hand with no connector
at all.

What the widget does give you for free, and it is not nothing: the answer bubble,
grounding citations rendered as a Sources list, and tool cards. Set against a
permanently-empty proactive panel, two untouchable tabs, Google styling that
[cannot be themed](../reference/google-ui-modules/ui-module-integration.md), hardcoded copy and
prompt chips, and no markdown rendering — **for a copilot embedded in a
customer's own console, build the chat UI.** `@gecx/companion-kit` already wraps
`@assistant-ui/react` over exactly this path, which is the shape this product
wants.

### 7 · What is the conversation lifecycle?

**One conversation = one chat thread.** Not one per user session — per thread.

- **Isolation is per conversation.** A fresh conversation asked "what kind of
  case did I say I was working?" answered that it could not find that in the
  transcript (`e11_lifecycle.py`). Nothing leaks between conversations.
- **A completed conversation is dead.** After `conversations:complete`, a
  reactive query returns `400 FAILED_PRECONDITION: Conversation has completed.`
  There is no reopening it, so "end the thread" and "complete the conversation"
  are the same act — and a host that completes conversations on tab close will
  destroy the user's chat history.
- **The transcript is a separate, writable channel.** It stays empty on its own,
  but a host *can* write to it — and that is the one context-injection route
  that works (below).

So: a new conversation per chat thread, kept open for the life of that thread,
completed only when the user discards it. Thread list = conversation list, which
`conversations.list` supports.

---

## Getting the host's data into the copilot

Two routes were tested with an invented fact no model could otherwise know
(`e8_context_injection.py`):

| Route | Result |
|---|---|
| `conversations:ingestContextReferences` — a named JSON blob on the conversation | **Ignored.** Ingest returns 200 and echoes the stored content; the copilot then answered "Could you please provide the case ID or number?" |
| A seeded `END_USER` transcript turn carrying the same facts | **Used.** "The document was rejected because it was missing the provider's tax ID. The assigned analyst is Devin Okafor." |

`ingestContextReferences` is a real, public v2beta1 method (`APPEND`/`OVERWRITE`,
`JSON` or `PLAIN_TEXT`) and it stores what you send. It just does not reach the
reactive companion here. Note the pilot's own QA log records a project flag
named `companion_agent_context_reference` — the name suggests this is exactly
what that flag turns on, which is the first thing to try before writing this
route off.

Until then, **the transcript is the injection seam**: write the record the agent
has on screen as a message, then ask. It works today and needs nothing enabled.

---

## What a reactive-only copilot needs

```
browser chat UI                      your backend                     Google
──────────────                       ────────────                     ──────
send message  ──────────────────►  conversations.create (per thread)
                                   participants.create HUMAN_AGENT
                                   [optional] write context as a message
                                   participants:analyzeContent
                                     assistQueryParams.isReactiveQuery: true
                                     textInput.text
                                   ◄── 200 { answerRecord, companionSuggestion:{} }
                                   hold the answerRecord
                                                                   ~2-7s later
                                   push endpoint / streaming pull ◄── suggestions topic
                                   match answerRecord
render answer ◄─────────────────  answer text + toolCalls + groundingMetadata
confirm a tool ─────────────────►  analyzeContent suggestionInput CONFIRM
                                   ◄── tool result on the same topic
```

Minimum provisioning, all verified in this spike:

1. A **companion agent** with one `skillConfigs` entry (`guidanceSkillConfig`)
   carrying the overarching guidance, plus `cesToolSpecs` / `toolsetTools` marked
   `reactiveEnabled` for anything it must do or look up.
2. A **conversation profile** attaching that companion under
   `humanAgentAssistantConfig.humanAgentSuggestionConfig.companionAgent` **and**
   a `notificationConfig` topic with `messageFormat: JSON`. Nothing else is
   required — no generators, no STT config, no lifecycle topic.
3. A **subscription** on that topic your backend reads. Push needs a public URL;
   a pull subscription needs nothing and delivers the identical payload, so
   local development is fully viable.

What is *not* required: an END_USER participant, a caller, transcript messages,
a data-store agent, or the proactive path.

---

## What the `companionAgents` surface actually exposes

Undocumented, so it was probed rather than read (full detail as UIM-48 to UIM-52
in `docs/reference/qa-log.md`). Two techniques did the work, and both are reusable on any
Google API that is ahead of its published discovery document:

- **An invalid `updateMask` enumerates the valid ones.** `?updateMask=nope`
  returns `A valid update_mask could be paths: skill_configs, toolset_tools,
  ces_tool_specs, ces_app_specs, ces_workflow_specs,
  companion_agent_workflow_specs, display_name, description.` — including
  `ces_app_specs` and two workflow-spec fields that appear in no document we
  hold, and are the obvious next thing to try for attaching a whole CES app
  rather than individual tools.
- **A wrong-type value is a positive existence test.** Unknown nested fields are
  dropped silently with a 200, so sending `{"someField": 12345}` and getting a
  400 that names the proto type proves the field exists. That is how
  `guidanceSkillConfig.dataStoreAgent` (TYPE_STRING) and `cesAppSpecs`
  (`CesAppSpec`) were confirmed, and how `reactiveSkillConfig`,
  `knowledgeSkillConfig` and seven other guesses were ruled out.

Worth knowing before you provision one: a `SkillConfig` holds only
`skillTriggeringEvent` and `guidanceSkillConfig`; the event accepts
`CUSTOMER_MESSAGE` and `AGENT_MESSAGE` and you may have exactly one entry
(`skill_configs must only contain one instance of each type`); and
`AGENT_MESSAGE` — the obvious candidate for "the agent asked something" — has no
effect on reactive at all.

## Still open

- **A CES data-store search tool that returns content.** Every knowledge answer
  in this spike was ungrounded because the pilot's corpus returns `{}` to us.
  Proving the knowledge story end to end means our own CES app with a search tool
  over a `us` data store we own. This is the single largest remaining unknown for
  the product pitch, and it is a build, not a test.
- **`companion_agent_context_reference`.** Whether that project flag makes
  `ingestContextReferences` visible to the reactive agent. If it does, structured
  context injection beats writing pseudo-transcript.
- **The STREAMING transport.** Reaching it needs a notifier server; what Google
  API that server calls for `streaming_reactive_companion_suggestions` is not
  established.
- **Thread durability over hours or days**, and any cap on turns or context
  length in one conversation.
- **Latency under a real corpus.** 7s with an empty search tool is the floor, not
  the number a loaded data store will give.

## Reproducing

```bash
cd docs/research/reactive-companion
../../middleware/gateway/.venv/bin/python -u e1_human_only.py     # or any other experiment
```

`probe.py` holds the shared client (ADC, one REST helper, `ask()` which submits a
reactive turn and waits for its answer on the feed). Resources created by this
spike, safe to delete: companion `NTgzNTY3OTk1NDY1MzY3NTUz`, profile
`lIokoUNETk-qn2ZDHjQasg`, subscription `suggestions-2-probe-b`.
