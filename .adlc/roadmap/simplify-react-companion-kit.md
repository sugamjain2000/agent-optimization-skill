# Simplify React Companion Kit and Dialogflow normalizer

While Google UI Modules (`<agent-assist-companion-agent>`) is our default assistance renderer, we retain the React renderer (`AssistPanel` + `companion-kit`) behind the `LiveAssistPanel` (`"uim" | "react"`) seam for capabilities that are not yet available in UIM.

Today, the vanilla React path runs through `provider_events/normalizer.py` (1,677 lines) and `middleware/client/src/core/` (`client.ts` 1,344 lines, `recording-schema.ts` 1,879 lines, `canonical-reducer.ts` 439 lines, `reducer.ts` 315 lines, `guidance-feed.ts` 103 lines) — over 5,700 lines that shred each Dialogflow `companionSuggestion.guidances[]` object into separate synthetic events (`proactive.guidance`, `tool.execution`, `gate.pending`, `workflow.state`) and then re-reduce them in the browser.

We want to drastically cut the LOC in the React path and upgrade its fidelity to match what we learned from the Dialogflow API contract — **with zero code sharing or interdependence between `uim/` and the vanilla React stack**.

## Known constraints

- **Strict zero interdependence (`uim/` $\perp$ React `kit/`):** `provider_events/normalizer.py` and `middleware/client/` must never import from `uim/`. `uim/` remains isolated to Google's web component.
- **Keep the `guidance` unit whole:** In Dialogflow's API, a `guidance` item already carries its `displayTitle`, `suggestedAction`, `suggestedReply`, `citations[]`, and grounding `toolCalls[]`. Preserve that co-location across `provider_events/normalizer.py` and `GuidanceItem` so React cards natively display which tools and citations grounded each card without client-side event correlation.
- **Single-pass client reducer:** Collapse `canonical-reducer.ts` + `reducer.ts` + `guidance-feed.ts` into one flat state reducer in `middleware/client/src/core/`.
