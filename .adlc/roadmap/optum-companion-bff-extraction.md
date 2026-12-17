# Optum Companion and Dialogflow BFF extraction

Bring the Optum pilot's complete conversation/assistance runtime into the demo
console: Companion Kit endpoints, Dialogflow lifecycle, async events, text,
paired audio, replay, cleanup, feedback and generic workflow mechanics. Keep
the existing cockpit; keep customer-specific tools and data in Optum.

The [specification](../spec/optum-companion-bff-extraction.md) is approved and running;
the [assessment](optum-leave-behind-extraction.md) pins source
and verification evidence. It identifies real Kit URL/controller integration,
continuous SSE fencing, and tool-ingress gaps that must be fixed instead of
copied. The post-testing source is pinned at `5e757dc`; implementation runs
through the local integration gate.

## Known constraints

- Standalone and paired hosts share provider lifecycle and one event log.
- Preserve `companion_event_v1`; no new event vocabulary or cockpit rewrite.
- Port durable transactions and security together with routes, not just route
  signatures. Treat live tool ingress as a separate trust boundary.
- Source tests do not replace actual Kit-to-BFF, two-browser audio or live
  neutral-profile acceptance.
