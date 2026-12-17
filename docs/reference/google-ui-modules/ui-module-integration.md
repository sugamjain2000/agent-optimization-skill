---
type: Architecture
description: How the gstatic Companion Agent web component plugs into a host desktop — the connector, the event bus, and which half of the work stays yours.
---

# Embedding the Companion Agent UI module

Google ships the Companion Agent as a prebuilt web component on gstatic,
`<agent-assist-companion-agent>`, alongside a connector that owns transport. This
covers how a host application wires the two together and what the host remains
responsible for. It assumes familiarity with the Companion Agent runtime; the element is one
renderer over that runtime, not a second implementation of it.

The element itself is undocumented — it has no API page, and it is absent from the
Container V2 `features` enum — while the connector it depends on is documented. Shapes
below were traced from the shipped bundles.

## The two scripts

Both are required, in order. The connector class lives in `common.js`, not in the
element's own bundle.

| Script | Size | Provides |
| :--- | :--- | :--- |
| `v1/common.js` | 392 KB | `UiModulesConnector`, the REST client, the event bus |
| `v1/companion_agent.js` | 1.26 MB | The custom element |

⚠️ **A snippet that loads only `companion_agent.js` produces an inert element** — the
connector it expects is never defined.

## Versioning

📎 Per paired-programming session, 2026-09-03 — not yet independently verified.

Three CDN paths, not one:

| Path | Purpose |
| :--- | :--- |
| `agent-assist-ui-modules/companion_agent.js` | Evergreen production |
| `agent-assist-ui-modules/v1/companion_agent.js` | Versioned production |
| `agent-assist-ui-modules/staging/companion_agent.js` | Release candidates, ahead of weekly prod rollout |

`v1/` is stated as an additive-only contract — existing attributes, event payloads and
protobuf field mappings won't be renamed or removed within it. There is no minor-version
folder for this element (older Container feature modules had `v1.4/`-style folders; this
one does not), so `staging/` is the only early-warning signal for an upcoming change.


## The bus

All host-to-module traffic is DOM `CustomEvent`s on a single target.

⚠️ **That target is `window._uiModuleEventTarget`** — an ordinary `HTMLDivElement`,
not `document` and not `window`. Events dispatched anywhere else are ignored with no
error and no console warning.

> ✅ Verified 2026-09-03 — dispatching `conversation-initialized` on `document` had no
> effect; the same event on `window._uiModuleEventTarget` rendered the module.

Names are optionally namespaced as `<namespace>.<event>` via
`config.uiModuleEventOptions.namespace`, which is what allows more than one module
instance per page.

## Connector variants

`common.js` ships four, selected by `agentDesktop`:

- `Api` — the connector calls Dialogflow itself
- `event-based` — adds a Socket.IO channel to a notifier server you host, required for
  voice and omnichannel
- `LivePerson` and `GenesysCloud` — lazy-loaded from gstatic

`ClientOnlyConnector` is a separate export implementing the cross-frame `postMessage`
bridge (`{eventType: "google-agent-assist-uim-event", title, payload}`), which is what
makes iframe embedding a first-class option rather than a workaround.

## Container V2 vs the standalone element

📎 Per paired-programming session, 2026-09-03 — not yet independently verified.

`<agent-assist-companion-agent>` is the official standalone element for a custom
CRM/copilot layout — this is the correct integration point for a bespoke React host.
`<agent-assist-ui-modules-v2>` (`v2/container.js`) is a separate, larger bundle combining
Smart Reply, Summarization, Generative Knowledge Assist, Transcript and Knowledge Search
into one multi-tab suite — the two are not layered, they're alternatives for different
integration shapes. There is no npm package; gstatic script tags are the only distribution.
An open-source reference exists at
[GoogleCloudPlatform/agent-assist-integrations](https://github.com/GoogleCloudPlatform/agent-assist-integrations).


## What stays yours

The module renders. It does not observe the conversation. The host dispatches
`active-conversation-selected` and an `analyze-content-requested` per turn; the
connector calls Dialogflow; the module draws the result.

`apiConfig.customApiEndpoint` points the connector at a proxy instead of
`dialogflow.googleapis.com`, which is how an existing BFF stays in the path — it has to
speak Dialogflow v2beta1 REST to do so.

⚠️ **`authToken` is sent verbatim as the `Authorization` header** — the connector does
not prepend `Bearer`. Against Google directly, supply the whole header value.

## Auth token lifecycle

📎 Per paired-programming session, 2026-09-03 — not yet independently verified.

`connector.setAuthToken(token)` updates the REST config and, if a socket connection is
already open, reconnects it and re-subscribes to every active conversation — one call
covers both transports. On a 401 the socket emits `unauthenticated` and the connector
dispatches `dialogflow-api-authentication-error`; it does not refresh the token itself,
so the host must catch that event, mint a fresh token, and call `setAuthToken()` again.
Recommended cadence for a standard 1-hour OAuth token: refresh proactively at the
50–55 minute mark rather than waiting for the 401.

## Multiple instances

📎 Per paired-programming session, 2026-09-03 — not yet independently verified.

More than one `<agent-assist-companion-agent>` per page — distinct connectors, distinct
`uiModuleEventOptions.namespace`, distinct `conversationName`s — is stated as an intended,
architected configuration, not an incidental one. `window._uiModuleEventTarget` is shared
across every instance on the page; namespacing partitions the event names travelling over
it rather than giving each instance its own target. Internal conversation state is keyed
by `conversationName`, so instances don't collide there either.


## Content-Security-Policy

✅ Verified 2026-09-03 — a strict CSP with no `unsafe-eval` mounted and drove the
element cleanly (guidance, workflow, tool cards, and a full reactive round trip), with
zero console errors on a fresh tab. Neither bundle contains a single `eval(` or
`new Function(` call.

```
script-src 'self' https://www.gstatic.com;
connect-src 'self' https://fonts.gstatic.com;
style-src 'self' 'unsafe-inline';
font-src https://fonts.gstatic.com;
frame-src 'self' data: blob:;
img-src 'self' data: https://www.gstatic.com;
```

⚠️ **Icons fetch from `fonts.gstatic.com` over `connect-src`, not `img-src`.** Every
Material icon (`s%build`, `s%chat`, `s%search`, the pager arrows, send, mic, settings —
every icon in the element) is retrieved as an XHR to
`fonts.gstatic.com/s/i/short-term/release/googlesymbols/*.svg`, checked under
`connect-src`. A policy allowing icons only via `img-src` — the more natural first
guess — leaves every icon silently broken (`Error retrieving icon`, HTTP status 0) while
the rest of the element keeps working, so this is easy to miss in testing unless every
icon is checked.


## Gotchas

**Symptom:** the module renders an empty white panel indefinitely.
**Cause:** nothing has emitted `conversation-initialized`. Until then the module shows a
`mat-spinner` whose stroke has no colour, which is visually indistinguishable from blank.
**Fix:** dispatch `active-conversation-selected` so the connector creates the conversation,
or emit `conversation-initialized` directly with `{conversation, participants}`.

**Symptom:** styling of the surrounding app is unaffected, but the module's own look
cannot be themed.
**Cause:** Angular emulated encapsulation attribute-scopes every rule the module ships, so
its CSS cannot escape — and it declares `color` and `font-family` itself, so host values do
not reach in. Only unguarded inherited properties (`letter-spacing`, `word-spacing`) cross.
**Fix:** none through supported inputs.

> ✅ Verified 2026-09-03 — set `--mdc-theme-primary` and `--mat-sys-color-primary` on
> `:root` (the Material 3 theming tokens this build's own CSS uses internally), on the
> chance emulated encapsulation still lets a custom property pierce through the way it's
> designed to elsewhere. It doesn't: a fixed element's computed color was identical
> before setting the properties, while they were set, and after removing them. The
> Settings tab exposes a theme dropdown that is a local signal with no host input either.

> ⚠️ Reskinning a console for a customer will not reskin this panel. It stays Google-styled
> while everything around it changes.

**Symptom:** subtle timing or scheduling oddities in a React host.
**Cause:** the bundle carries zone.js, which patches `Promise`, timers and
`addEventListener` globally on the document it loads into.
**Fix:** if it bites, isolate in an iframe and drive the module over the `postMessage`
bridge.

## Related
- [ui-module-payloads.md](ui-module-payloads.md) — the response shapes that decide whether anything renders.
- [ui-module-triggering.md](ui-module-triggering.md) — what makes suggestions and tools fire in the first place.
- [tools.md](tools.md) — the full tool-call shapes and the Tool history tab.
- [connector-and-bus.md](connector-and-bus.md) — the connector config surface in full.
