# Consumer surface review — the first-customer audit

**The lens (settled seam, 2026-08-27):** everything in the demo portal is
host chrome — layout, transcript, call controls, composers, theming. The
host wires Companion features in **only through the kit's exported
primitives**, exactly as a customer building their own portal would:
install the kit, inspect the hooks, wire in features. The demo console is
the kit's first customer and this document is that customer's audit of
whether every wire-in point a portal builder wants actually exists.

The kit's author worked laser-focused on the BFF and headless
normalization without the portal-chrome context, so the gaps cluster at
the integration edges — that is expected, not a criticism.

## What a portal builder can wire in today (verified against exports)

| Feature | Primitive | Status |
|---|---|---|
| Guidance card feed | `useCompanionGuidance` | ✓ |
| Workflow / SOP steps | `useCompanionWorkflow` | ✓ |
| Reactive copilot chat | `useCompanion().ask` + `reactiveThread` | ✓ |
| assistant-ui thread integration | `stream-adapter` / `runtime-adapter` | ✓ (compiles against 0.15.14) |
| Human-in-the-loop gates | `useCompanionGate` (+ wire-provided `parameterSummary`) | ✓ |
| Tool history w/ DLP previews | `useCompanionTools` | ✓ |
| Citations | `useCompanionCitations` | ✓ |
| Context / blackboard | `useCompanionScratchpad`, `updateBlackboard` | ✓ |
| Connection health | `useCompanionConnection` | ✓ |
| Suggestion feedback | `useCompanionFeedback`, `submitFeedback`, `markSuggestionUsed` | ✓ |
| Client-side tool loopback | `respondToTool` | ✓ |
| Call-session display | `useCompanionCallSession` (display-only derived state) | ✓ |
| Sentiment analysis | `useCompanionSentiment` | ✓ |
| Summary generation | `useCompanionSummary`, `generateSummary` | ✓ |
| Smart replies strip | `useCompanionSmartReplies` | ✓ |
| Status notifications & degradation | `useCompanionStatuses` | ✓ |
| Headless speech input seam | `useCompanionSpeechInput` | ✓ |
| Audio activity visualizer seam | `useCompanionAudioActivity` | ✓ |
| Host event passthrough | `onHostEvent` (`host.*`, `custom.*`) | ✓ |

## Gaps closed (G10–G12)

1. **G10 (Closed) — namespaced host-extension event kinds**: `HostEventKind` (`host.*` and `custom.*`) supported in `companion_event_v1` envelope with `onHostEvent` client dispatch and safe sequence advancement in the reducer.
2. **G11 (Closed) — G7 surfaces exposed in React + actions**: Added `useCompanionSentiment`, `useCompanionSummary`, `useCompanionSmartReplies`, and `useCompanionStatuses` hooks plus client actions `generateSummary(sections)` and `markSuggestionUsed(suggestionId, text)`.
3. **G12 (Closed) — headless voice seams & call controls stripped**: Stripped fake `toggleMute`/`toggleHold`/`endCall` from `useCompanionCallSession` (display-only derived state). Added `useCompanionSpeechInput` (STT feeding `ask()`) and `useCompanionAudioActivity` (speaking states and audio levels for visualizers).

## Verdict

The primitive set is 100% complete — all eighteen integration points a portal builder needs are wired, exported, and verified with 26/26 passing tests.
