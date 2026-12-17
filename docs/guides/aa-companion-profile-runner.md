# aa-companion profile runner

The evidence table for the live full-stack test: every surface the
console can fire, against what the **aa-companion** conversation profile
actually has configured. Configured rows are testable end-to-end now;
flagged rows get tested synthetically (director + catalog) and we come
back once the config side exists.

**Provenance.** Read-only describes on 2026-08-27 (ADC, quota project
per request): the conversation profile and the companion agent it
points at — displayName "Cymbal Health Plan — Member Services",
described as the brand-neutral mirror of the cymbal-payor config pack.
Resource identifiers never enter this repository — the repository gate
blocks them; the backend reads them at runtime from an **untracked**
TOML via `CONSOLE_CONFIG` (see `middleware/gateway/src/companion_gateway/config.py`,
`ProviderConfig`).

## The table

| Console surface | Director proof | Wire payload | Needs on the profile/companion | Configured? | Notes |
|---|---|---|---|---|---|
| Live transcript (turns, per-turn times) | Caller / Agent / composers | `human_message` | The conversation itself | ✅ | Lands with M6 text slice. |
| Lifecycle + stage chip | Start / End / Fail call | `conversation_state` | The conversation itself | ✅ | |
| Voice streams + media | Start voice | `participant_media` | STT config | ✅ | chirp_3, LINEAR16 @ 16 kHz, per-request language detection. Voice slice comes after text. |
| Proactive guidance cards | Guidance | `proactive_guidance` | Guidance skill instructions | ✅ | Four `CUSTOMER_MESSAGE` instructions: verify the member, explain the PA denial, explain the biosimilar step-therapy requirement, offer the appeal. |
| Knowledge sources on guidance | Guidance | `proactive_guidance.knowledgeSources` | Data-store grounding | ✅ | A data-store agent is attached to the guidance skill. Live snippet shape gets verified in M6. |
| Reactive Q&A (operator asks) | Operator asks | `operator_inquiry` + `companion_message` | Companion reactive path | ✅ | Inherent to the companion; all four tools are reactive-enabled. |
| Tool history + tool rows | Run tool / Fail tool | `tool_execution` | CES tools | ✅ | `cymbal_lookup_member`, `cymbal_check_pa_status`, `cymbal_check_formulary`, `cymbal_submit_appeal` — all proactive + reactive. |
| Confirmation gate | Gate | `gate_pending` | A tool with confirmation REQUIRED | ✅ | `cymbal_submit_appeal` requires confirmation — the live gate beat: filing the appeal asks the operator first. |
| Smart replies strip | Replies | `smart_reply` | Smart-reply feature | ❌ **flag** | Not configured anywhere on the profile or companion. |
| Sentiment indicator | Sentiment | `sentiment` | Sentiment analysis config | ❌ **flag** | Not configured. |
| Summary tab / Generate | Summary | `summary` | Summarization skill/generator | ❌ **flag** | Not configured. Firing Generate live should yield a typed degradation — a real test of the `companion_status` surface. |
| Live translation | Translation toggle | `translation` | Translation feature | ❌ **flag** | Not configured. STT language detection is on, so the voice side is translation-ready; the feature itself is absent. |
| Workflow card + blackboard capture | Workflow / Gate | `workflow_state`, `blackboard_update` | Workflow skill | ❌ **flag** | No workflow skill on the companion. |
| Companion status notices | Status | `companion_status` | — (emitted on degradations) | ➖ | No config to add; exercised synthetically, and expected live when firing the flagged surfaces. |

Guidance nuance worth watching live: the configured instructions are
action-style (steps + tool references) — none carries a suggested-reply
text, so `proactive_guidance.suggestedReply` may stay empty on this
companion even though the card renders it. Note it when the M6 slice
runs; if a reply-bearing instruction is wanted for the demo beat, that
is a config-side addition.

## Backend wiring facts (for the M6 transport)

- The profile publishes suggestion events to a Pub/Sub topic
  (JSON format) **and** has bidirectional streaming enabled — the M6
  normalizer can consume either; bidi streaming is the default lean.
- Language code `en-US`; automated-agent config is empty (human-only —
  matches the single-operator console).

## Come back for (the flagged rows)

Config-side additions on the companion/profile, each its own approval
before mutation: a smart-reply feature, sentiment analysis, a
summarization skill (the console's summary tab currently renders
sections from the generator — section names come from config), a live
translation feature, and a workflow skill if the workflow beat should
run live rather than from fixtures. Until then those surfaces stay
covered by the director and the fixture catalog.

## Future spike: BFF-injected workflows (no API today)

Nothing in today's API carries workflows — but the BFF owns the wire,
so the console can still run them. The idea (Bobby, 2026-08-27):
register a dummy CXAS "workflow tool" on the companion; when the agent
decides to call it, the BFF intercepts that tool call instead of
executing anything and emits kit-canonical `workflow.update` /
`blackboard_update` envelopes itself — the companion's own reasoning
becomes the workflow trigger, and the frontend renders it through the
existing contract untouched. Open questions for the spike: whether an
intercepted tool call can be swallowed without the companion surfacing
a failure, where the step-machine state lives (BFF memory vs. tool
parameters), and how capture (`requiredVariables` →
`updateBlackboard`) round-trips into later tool calls.
