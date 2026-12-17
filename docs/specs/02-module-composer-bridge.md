# 02 · Module composer bridge (REQ-G4)

**Today.** The Google module's own composer (`Your assistant → Say something
to your assistant`) is dead: Send throws `Uncaught Error: Invalid
conversation ID` inside the module's connector and no request leaves the
page; Enter does not submit at all (UIM-54). Cause: `UimAssistPanel.tsx`
bootstraps the module with a synthetic conversation (`SPIKE_CONVERSATION` in
`cockpit/assist/uim/bridge.ts`), and the connector tries to run its own
`analyzeContent` against it. Meanwhile the console's reactive path works
end to end (`kitClient.ask()` → `/api/v1/kit/inquiry` → feed →
`pushReactiveTurns`), so the module only needs to be told to *ask us*.

**Change.**
- Intercept the module bus: listen for `analyze-content-requested` events
  whose `detail.request.textInput.companionQuery` is set and whose
  `detail` did not originate from our own `pushReactiveTurns` (mark ours
  with a nonce prefix; the bridge already uses `reactive-<messageId>`).
  `preventDefault`/stop the connector from calling Google itself if the bus
  offers that; if it does not, keep the connector unconfigured for reactive
  (`reactive-api` attribute) so its own call is a no-op, and document which.
- Call `kitClient.ask(companionQuery)`; the answer arrives as a reactive
  turn on the feed and `pushReactiveTurns` already replays it into the
  module's chat with `reactiveNonce(messageId)`. Make sure the question
  bubble the module rendered locally and the one we replay are the same
  bubble (reuse the module's nonce as the message correlation, or suppress
  our replay of the question when the module already shows it).
- Conversation identity: the module needs a well-formed conversation
  resource name and it must be stable for the call. Derive one from the call
  id on the client (`projects/console/locations/local/conversations/<callId>`)
  — never the real provider name (`event-contract.md`). Replace
  `SPIKE_CONVERSATION` with this per-call name everywhere in the bridge.
- Enter-to-submit lives inside Google's shadow DOM; do not patch it. Record
  in the QA log that Send is the module's submit.

**Tests.** Bridge unit tests with a fake bus: a module-originated
`analyze-content-requested` with a `companionQuery` calls `ask` exactly once
and is not echoed back as a second question; our own proactive/reactive
pushes do not trigger `ask`; the conversation name is derived from the call
id and stable across pushes.

**Verified when.** Live on `join-uim.html`: type a question in the module's
composer, press Send, the answer appears in the module's chat within the
reactive latency already measured (UIM-43), and the backend log shows one
`/api/v1/kit/inquiry` per question.
