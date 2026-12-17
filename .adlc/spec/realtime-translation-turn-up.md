---
state: active
area: agent-desktop
surfaces: [frontend, backend, companion-kit]
owns:
  - capability-gated bidirectional translation toggle
  - pre-analyzeContent English wire relay for Companion
  - dynamic two-participant voice STT language switching
related:
  - voice-conversation-runtime
  - single-room-customer-leave-behind
  - companion-workflows-and-uim-delivery
code:
  - middleware/gateway/src/companion_gateway/conversations/
  - middleware/gateway/src/companion_gateway/provider_events/
  - frontend/src/cockpit/transcript/
---

# Real-time bidirectional translation and English wire relay

## Problem and outcome

Bilingual customer calls need original utterances and translated text together in
the transcript while keeping English-authored Companion guidance, knowledge
grounding, and Guided Workflows responsive across both solo-presenter and
two-browser paired sessions (`AADC-003`).

When translation is active on a translation-capable session, caller turns in the
configured customer language (`es-US` by default) translate to English before
calling primary Dialogflow `AnalyzeContent` and `CueService`, while human-agent
turns translate from `en-US` into the customer language and emit correlated
`companion_event_v1` `translation` envelopes.

## Requirements

### Capability-gated session toggle

As an agent or presenter, I want translation controls to appear only when the
session supports translation so unconfigured installs never advertise dead UI.

- When `translation_capable` is `false`, the desktop omits
  `transcript-translation-toggle`.
- When `translation_capable` is `true`, toggling translation mid-call updates
  future turns via `POST /api/v1/conversations/sessions/{id}/translation`
  without placing `"Translating..."` spinners on historical transcript turns.

### Role-driven pre-`AnalyzeContent` English wire relay

As a specialist using English Companion workflows and knowledge, I want
non-English caller utterances relayed in English on the Companion wire while
preserving the caller's original text in the transcript.

- On `END_USER` turns while `translation_enabled` is `true`, the gateway
  translates `customer_language -> en-US` before `AnalyzeContent` and
  `CueService`, preserving the original utterance in session messages.
- On `HUMAN_AGENT` turns while `translation_enabled` is `true`, the gateway
  translates `en-US -> customer_language` and emits a turn-correlated
  `translation` event.
- Translation resolves through native Dialogflow `TranslationContext` generators
  first, falling back to Vertex AI `gemini-3.8-flash` (`location="global"`,
  `thinking_budget=0`) and the deterministic offline lexicon in hermetic mode.

### Provider normalization and dynamic voice STT switching

As an operator running either solo two-mic voice or a two-browser paired call, I
want voice recognition language and suggestion normalization to stay synchronized
with the session toggle.

- Provider normalization concatenates `suggestionResults`,
  `humanAgentSuggestionResults`, and `endUserSuggestionResults` without `or`
  short-circuiting and extracts nested `translatedMessage` (`{text, languageCode}`)
  objects cleanly.
- Toggling translation during an active browser voice session switches the caller
  `ParticipantInput` STT `language_code` (`es-US` <-> `en-US`) and rotates the
  caller `BidiStreamingAnalyzeContent` stream immediately.

## Constraints and non-goals

- **No legacy Gemini models:** All Vertex AI translation fallback calls use
  `gemini-3.8-flash` on `location="global"` (`check_model_hygiene.py`).
- **No duplicate human turns:** Translated text feeds the Companion wire once per
  turn and never appends a second synthetic transcript bubble.
- **Non-goal — telephony PSTN media bridging:** Browser chat and browser voice
  (solo and paired) are in scope; PSTN SIP translation trunks remain out of scope.

## Decisions

| Decision | Choice | Why | Revisit when / Settled by |
|---|---|---|---|
| Companion wire language | Relay English (`en-US`) before `AnalyzeContent` | Keeps English Companion skills and workflows firing | Multi-locale Companion parity; Bobby |
| Vertex AI translation fallback | `gemini-3.8-flash` (`global`, `thinking_budget=0`) | Current low-latency non-legacy flash model | Newer global flash GA; Bobby |
| Suggestion array handling | Concatenate all three suggestion lists | Prevents `or` short-circuit dropping `endUserSuggestionResults` | Upstream unified array; Bobby |

## Acceptance criteria

1. Sessions with `translation_capable=false` hide `transcript-translation-toggle`;
   capable sessions toggle mid-call without spinning earlier transcript turns.
2. Nested `translatedMessage` dicts and `endUserSuggestionResults` normalize
   into correlated `companion_event_v1` `translation` payloads without stringified
   dict artifacts.
3. Spanish `END_USER` turns relay English text to primary `AnalyzeContent` and
   `CueService` while displaying both Spanish and English in the transcript across
   solo and paired rooms.
4. Flipping translation during live browser voice updates caller STT
   `language_code` and rotates the caller BiDi stream cleanly.
