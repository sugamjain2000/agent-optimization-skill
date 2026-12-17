# Voice pilot improvements for Demo Console

The tables below preserve the September 13 comparison and earlier port work.
The later [audit](../fix/voice-pilot-port-audit.md) corrects several
verdicts. Current release decisions live in [scope](../deliverable/scope.md), designs in the
[port specs](../spec/README.md#voice-pilot-port-batch), and execution state in the
[build record](../work/voice-pilot-port-candidates/BUILD.md).

## Current work — September 14–15, 2026

### Testing and Verification Execution Updates (September 15, 2026)

Learnings from the initial 5 units (specifically the multi-hour runtime in Unit 05 due to full test suites and typechecks running on network filesystem after each micro-edit):

1. **Targeted Inner-Loop Verification**:
   - Workers must execute only the single test file or specific test function under development (`pytest tests/test_foo.py -k test_bar` or `npm test -- -t "name"`).
   - Never invoke cross-package full test suites (`pytest` across all gateway tests, full `vitest` suites, or `make check`) during inner-loop editing.

2. **Tiered Gates & Split CI**:
   - **Inner Loop / Worker Gate**: Fast targeted unit test on the modified function.
   - **Package Gate**: Run once per affected package (e.g., `npm test` in `middleware/client` or `pytest` in `middleware/gateway`) before reporting completion.
   - **Integration / Repository Gate**: Run `make check` / `make ci` **once** on the integration branch at the conclusion of the unit or batch, not inside worker micro-loops.

3. **Scope Decoupling**:
   - Avoid cross-stack units that span gateway async lifecycle, Firestore persistence, client SDK, UIM host, and React UI simultaneously. Separate backend gateway infrastructure and frontend UI into distinct sequential units.


UIM hosting/default, themes, reply staging, safe edits/receipts, assistance failure
isolation and Replay compatibility are built and verified in the
[UIM run](../work/uim-default-renderer/BUILD.md).

Bobby approved the next ports: Kit lifecycle/approval guards, then publishing
safeguards. Work stays local, preserves the existing working tree and makes no
cloud changes. Bobby then approved continuing with voice transcript and microphone wiring.

- [x] Kit: bound accepted operations; ignore wrong-call events and stale responses;
  preserve terminal state and cancel pending work on disconnect/reset.
- [x] Approvals: reject duplicate SDK submissions; rollback only the affected gate
  without replacing newer stream state or another gate's decision.
- [x] Publishing: adapt immutable snapshots, exact active-version comparison and
  drift checks to the existing portable guidance schema and sync command.
- [x] Verify regressions and existing integration checks; update this checklist.
- [x] Voice: display each speaker's interim transcript, settle by server identity,
  and keep provisional text out of Companion and recordings.
- [x] Presenter: wire agent Mute and put same-call audio recovery in call controls;
  preserve caller hold-to-speak, require a fresh press after Unmute, and guard retries.
- [x] Verify voice routing, teardown and rendered controls with the existing hermetic suite.

Verified locally: `make check` passed (203 Kit, 467 frontend, 1,081 relay,
148 Replay, 29 distribution and 67 publishing/tool-sync tests), plus all six
real Google bundle fixture scenarios, including the actual Replay iframe.
The lifecycle/approval and publishing regressions were reproduced before fixes.

The voice pass also passed the browser microphone pipeline with synthetic
audio and provider output, plus the actual Google Replay iframe scenario and
the production build. The
standalone presenter now displays per-speaker drafts, removes settled drafts from
the transcript runtime, preserves agent Mute through recovery and closes late
microphone acquisition after End/reset. Live speech recognition
accuracy remains a provider-backed check.

Implementation uses the existing client/canonical reducer and `push/scripts/sync.py`.
Publishing adds `active-version`; a published filename's snapshot is immutable,
partial updates do not count as complete versions, and drift reconciliation binds
an explicitly reviewed live digest. Local evidence stays in ignored
`.companion-publish/` beside the version files. This is observed drift protection,
not an atomic provider lock; live publishing was not exercised.

Source comparison refreshed at pilot `73f6aad`; Console HEAD is `031f9d0` with
earlier cockpit/UIM working changes preserved. Bobby approved integrating the
accumulated changes through a PR on September 14; `make ci` passed.
No new Make gates or authoring tree changes.

## Baselines and review checklist

- Console: `feat/shared-cockpit-presentation`, HEAD `80f9563`, **including the
  existing uncommitted shared-cockpit changes**.
- Pilot: `spec/twilio-inbound-agent-desktop`, reviewed through `0191ae9`, then
  checked `73f6aad`: that additional commit only updates the publishing CLI path.
- Pilot changes were compared with its original Optum fork, `47911d4`, as well
  as corresponding Console code. **Inherited differences are labeled below**;
  a difference between repositories is not necessarily a new pilot fix.
- [x] Mechanical fixes and build changes.
- [x] Dark mode and native theme integration.
- [x] Companion Kit lifecycle and event handling.
- [x] Google UI Modules default and integration completeness.
- [x] Cockpit layout, failure isolation and transcript hardening.
- [x] Backend tool errors, approvals and receipts.
- [x] Voice reliability; authoring and distribution boundaries.
- [ ] Select ports, update existing requirements/spec, then implement.

Evidence below is source and existing test coverage inspected, **not tests run
against a port**. Source links are pinned; refresh both revisions before building.

## 1. Mechanical fixes and build changes

| Code changed in pilot → Console counterpart | Difference and disposition |
|---|---|
| [TurnComposers.tsx][p-composer] → [TurnComposers.tsx](../../frontend/src/cockpit/transcript/TurnComposers.tsx), [useLiveConsole.ts](../../frontend/src/hosts/console/useLiveConsole.ts) | **Borrow the acknowledgement-aware composer**: pending state, duplicate-submit protection and clearing only after success. Correction to the first sweep: Console already serializes sends, keeps pending messages and offers Retry. Its composer clears immediately because the host callback returns void. When a message retry is required, the host can reject a new enqueue while the composer still clears that draft. Adapt composer and host together; preserve existing message IDs, retry and recorded-draft behavior. |
| [vite.config.ts][p-vite], [package.json][p-package] → [Vite config](../../frontend/vite.config.ts), [package.json](../../frontend/package.json) | Pilot makes catalog production output optional and separates frozen legacy type generation from its build. **Do not copy wholesale**: Console's generated types describe its current backend, and its multipage output includes supported demo, paired and Replay hosts. React deduplication is already present. Catalog exclusion needs a separate decision after checking its consumers. |
| Publishing scripts at [`73f6aad`][p-cli-change] → Console publishing tooling | Latest pilot change resolves the shared CLI from `aa-engineering` instead of the old skill name. **Check for stale paths, not a new publishing implementation**. Pilot component-folder consolidation and route deletions are repository cleanup, not reusable fixes. |

Proof to carry: [composer tests][p-composer-tests] cover pending submission and
failed-draft retention. Add the Console-specific case: submit while an earlier
message requires Retry. No new Make gates are proposed.

## 2. Dark mode

| Code changed in pilot → Console counterpart | Difference and disposition |
|---|---|
| [PortalTheme.tsx][p-theme], frontend startup/styles → [Console styles](../../frontend/src/styles/tokens.css), shared app startup | **Borrow theme state and initialization**: persistent light/dark/system selection, initialization before React mounts, system changes and safe storage fallback. Pilot defaults dark; adopting dark as Console's default is a separate product choice. Use Console's existing GECX tokens, not a copied theme tree. |
| Kit [theme.ts][p-native-theme] → [Google panel](../../frontend/src/cockpit/assist/uim/UimAssistPanel.tsx), [LiveAssistPanel](../../frontend/src/cockpit/assist/LiveAssistPanel.tsx) | Console currently forces the live Google wrapper light. Pilot synchronizes native light/dark/system through rendered Settings controls; preserves the active tab, inquiry draft, selection and focus; bounds retries and cleans up observers. **Borrow with its tests**. This is a DOM adapter, not a public Google theme API; isolate selectors and retain a usable panel when theme sync fails. |
| Pilot host theme binding → Console Replay iframe host | **Additional Console work**: Replay's isolated document needs theme propagation too. Changing the parent document's classes alone will not establish live/Replay parity. |

Proof to carry: [PortalTheme tests][p-theme-tests], [native theme tests][p-native-theme-tests]
and browser checks of tab/draft preservation. Include live and recorded Google panels.

## 3. Companion Kit core fixes

| Code difference → Console counterpart | Difference and disposition |
|---|---|
| Kit [client.ts][p-client] → [client.ts](../../middleware/client/src/core/client.ts) | **New pilot fix:** reject a second decision for a gate that is no longer pending, before another submission starts. Console checks gate existence but lacks that status guard. Port the small guard and concurrent-submission case. |
| Same client; inherited from Optum before `47911d4` → Console client | **Inherited gap, still worth borrowing:** accepted-operation deadlines, cancellation on disconnect, generation checks for late HTTP responses and preserving the first deadline. Console has HTTP request timeouts and stream guards; these do not settle every accepted operation. The post-fork pilot client diff is only the gate guard above, not this whole lifecycle package. |
| Pilot client and [reducer.ts][p-reducer] → Console client and [canonical-reducer.ts](../../middleware/client/src/core/canonical-reducer.ts) | **Borrow missing event guards:** ignore envelopes for another conversation before host callbacks; prevent late submitted/waiting state from reviving a terminal operation. Adapt to Console's canonical reducer shared with Replay. Preserve Console's prototype-safe lookups and nullable recording types. |

Proof to carry: [client regression tests][p-client-tests] cover late responses,
disconnect, operation deadlines and gate submission. Do not replace the whole
reducer or package to obtain these behaviors.

## 4. Google UI Modules as cockpit default

| Code changed in pilot → Console counterpart | Difference and disposition |
|---|---|
| Pilot Docker/Cloud Build `COMPANION_UI=uim`; [Vite][p-vite] still defaults `react` → [assist-view build config](../../frontend/build/assist-view.ts), [view settings](../../frontend/src/cockpit/assist/view-settings.ts), [demo.toml](../../demo-build/03-build/front-end/demo.toml) | **Use the existing Console setting** `assist_view.default = "google-ui-modules"` once integration gaps below are closed. Console already supports a build default and optional switching. No second cockpit or new parallel selection mechanism is needed. Pilot's hosted default does not mean all its local runs default to Google. |
| Kit [host.ts][p-host], [moduleRuntime.ts][p-module-runtime], [useUimHost.ts][p-host-hook] → [Console Google wrapper](../../frontend/src/cockpit/assist/uim/UimAssistPanel.tsx) | **Borrow reusable mounting and lifecycle**: ordered script loading, bounded readiness, retry after failed load, one active host, conversation-bound snapshots, listener/timer cleanup and inert UI until ready. Console already has loading and event deduplication; replace ownership carefully rather than stacking two hosts. |
| Host conversation/summary/reply callbacks → [LiveAssistPanel](../../frontend/src/cockpit/assist/LiveAssistPanel.tsx), Google wrapper, live host | **Close gaps before switching the default**: Console's live Google path does not wire native summary generation or suggested replies into the agent composer. Pilot supplies those callbacks and conversation metadata. Pilot stages suggested text for review; Console's React reply action sends directly. Decide that behavior explicitly rather than silently changing it during the port. |
| [bridge.ts][p-bridge], [analyze-content-adapter.ts][p-adapter], [sourceDisclosure.ts][p-sources] → [Console adapter](../../middleware/client/src/uim/analyze-content-adapter.ts) and bridge | **Borrow missing projection fixes**: preserve source kind/snippets, proactive article grounding, wrapped source cards and disclosure choices; avoid promoting ordinary private tool results into proactive Tools cards. Keep reactive approvals reachable and recognize a later receipt even when execution status is already completed. Preserve Console's workflow-variable projection. |

Proof to carry: [bridge tests][p-bridge-tests], host lifecycle tests and Console's
[Google acceptance path](../../frontend/acceptance/assist-view-google.spec.ts).
Check summary, inquiry, suggested reply, approval and citations in the same cockpit.
Native Google does not supply a Reject button; that remains an explicit renderer
capability difference to resolve, not a button a host refactor automatically adds.

## 5. Cockpit hardening

| Code changed in pilot → Console counterpart | Difference and disposition |
|---|---|
| [AgentCockpit.tsx][p-cockpit] → [CockpitView.tsx](../../frontend/src/cockpit/CockpitView.tsx) | **Borrow assistance-only failure isolation**. Pilot catches a React or Google panel render failure while transcript, composer and End remain usable, with a local retry. Console has no equivalent boundary. Mount it in the shared cockpit so live and Replay benefit. |
| Same cockpit grid and controls → shared cockpit/grid/control components | **Borrow layout constraints**: `minmax(0, …)` columns, `min-w-0` children and bounded control overflow. Console's fractional tracks and unconstrained controls can expand with long content. Adapt to our approved screen pop/optional CRM/call-controls layout; do not replace it with the pilot's left column. |
| [audioTranscript.ts][p-interim], pilot TranscriptPanel → [shared TranscriptPanel](../../frontend/src/cockpit/transcript/TranscriptPanel.tsx) | **Candidate for voice**: explicit interim text per speaker, participant-identity checks and clearing only the matching speaker on finalization. The shared Console panel lacks that interface. Avoid deduplicating utterances by text alone; legitimate repeated speech must remain visible. |
| Pilot session controller and phone controls → Console lifecycle and [ControlsPanel](../../frontend/src/cockpit/controls/ControlsPanel.tsx) | **Adapt selectively**. Pilot keeps the cockpit and registered phone available after calls. Its automatic summary/reset and chat restart are not Console's approved End/summary behavior. Console's mute display lacks a toggle callback in standalone controls; map it to the actual single-microphone speaker transport before claiming functional mute. Do not add all pilot softphone controls to core. |

Proof to carry: [cockpit tests][p-cockpit-tests] force failures in both renderers
and check that End/transcript/composer survive. Verify long text, narrow columns
and overflowing controls behaviorally; retain agent-right/customer-left bubbles.

## 6. Backend tools, approvals and completion receipts

| Code changed in pilot → Console counterpart | Difference and disposition |
|---|---|
| [live_normalizer.py][p-normalizer] → [provider_events/normalizer.py](../../middleware/relay/src/aa_companion_relay/provider_events/normalizer.py) | **Borrow CES content-error classification**: a JSON result containing an error must not become completed merely because content exists. Console's other `provider/normalizer.py` already handles JSON errors; the live push path is the gap. Fix and test the actual route, not the already-covered normalizer. |
| Kit types/adapter, [toolSubmission.ts][p-submission], host → Console Kit, Google wrapper and relay gate handler | **Specify and port together**: `reviewParameters` for allowed edits, bounded `resultReceipt`, and native Run/Rerun pending state. Console already accepts gate overrides in its SDK/relay, so extend that contract rather than invent another API. Preserve a Promise through the frontend callback chain so native controls remain pending until submission settles. |
| [gates.py][p-gates] and case tool → Console relay/tool boundary | **Generalize server safeguards**: validate the execution/conversation owner, allow only reviewed editable keys, keep retries on the same approved values/execution and return a bounded receipt. Pilot's member checks, case fields and confirmation references are tool-specific. Never expose all provider parameters as editable. |
| Adapter/bridge result handling → Console Google projection and recording contract | **Preserve meaningful outcomes**: result previews do not imply completion; cancellation is not a green success; a late receipt must still update the card. Changes need compatible Python/TypeScript DTOs and recording admission, not frontend-only fields. |

Proof to carry: pilot normalizer, bridge and [case creation tests][p-case-tests]
cover error envelopes, edited approvals, repeat submissions and receipts. Recast
fixtures around neutral tools; preserve old recordings and pinned evidence bytes.

## 7. Voice reliability — separate from generic cockpit fixes

| Code changed in pilot → Console counterpart | Difference and disposition |
|---|---|
| [useTwilioDevice.ts][p-device] → any future Console softphone integration | Generation fencing, bounded microphone/registration/presence waits, cleanup after cancellation, network recovery and reconciliation when a caller hangs up during acceptance. **Keep as a transport-specific candidate**; Console's current presenter/paired transport is different and already has its own lifecycle guards. |
| [telephony/media.py][p-media] and audio processing → Console audio/provider pipeline | Bounded audio queues, moving blocking persistence off the event loop, per-track resampling and speaker-specific interim handling. **Review against a selected transport before porting**. Twilio routing, SDK registration and deployment settings do not belong in a generic cockpit patch. |

Proof to carry if selected: pilot device cases for canceled setup, stalled
microphone/presence, network loss and pending End. A rendered recovery button is
not evidence that Console's underlying audio recovery works.

## 8. Authoring, distribution and Replay protection

| Code changed/different in pilot → Console counterpart | Difference and disposition |
|---|---|
| [Companion publisher][p-publisher] → [existing Console push tooling](../../demo-build/03-build/live-companion/push/README.md) | **Consider missing release safeguards**: immutable complete definitions, exact active-version comparison, readback and concurrency/drift protection. Console already has versioned configure/push/readback. Keep its tree and authoring schema; pilot publishing contains target-specific assumptions and a different wrapper schema. |
| New Kit host/modules → [vendor.py](../../repo-tooling/distribution/vendor.py) and package exports | **Required dependency work if the host is ported**: the Replay projection copies top-level `uim/*.ts` but only a fixed core set. Pilot host imports live-client types and additional helpers. Make the projection explicit; do not accidentally require the live SDK in the independent Replay package. Pilot also lacks Console's `/replay` export. |
| Citation/tool fields → relay DTOs, Kit types and [recording shapes](../../middleware/replay/recording-shapes) | **Preserve compatibility end to end**. Keep nullable fields, workflow variables, story UUIDs and pinned recordings. Trace citations from normalization through rendering; adding source-card styling cannot manufacture missing source metadata. |
| Pilot text utility, parked client functions and deleted routes → [conversation replay idea](conversation-replay.md) | **No ready-made conversation replay feature to copy**. Keep the existing plan for clicks driving both speakers through a real backend. Recorded Replay continues feeding the shared presentation without live operations. Pilot's removal of paired/chat paths is not a Console cleanup instruction. |

Keep customer policies, fixed caller data, single-agent auth, tool resource IDs,
call history and feedback product changes separate. No extra audit files, copied
cleanup ledgers or new Make checks are proposed.

## Implementation progress

- [x] Preserve existing Console work and refresh the source comparison.
- [x] Retain rejected composer drafts, isolate assistance failures and constrain
  cockpit columns; fix live CES error classification.
- [x] Port Kit lifecycle, event isolation and approval guards with regressions.
- [x] Integrate the portable Google host, summary/replies, citations and reviewed
  tool submission; preserve independent Replay distribution.
- [x] Add theme selection/native synchronization and configure the Google default.
- [x] Adapt publishing snapshots, exact readback and drift checks.
- [x] Adapt speaker drafts, agent Mute and same-call recovery to standalone presenter voice.
- [ ] Revisit bounded controls overflow only with Replay's options popup preserved.

[p-composer]: https://github.com/loso-code/aa-companion-voice-pilot/blob/0191ae9/frontend/src/cockpit/transcript/TurnComposers.tsx
[p-composer-tests]: https://github.com/loso-code/aa-companion-voice-pilot/blob/0191ae9/frontend/src/cockpit/transcript/TurnComposers.test.tsx
[p-vite]: https://github.com/loso-code/aa-companion-voice-pilot/blob/0191ae9/frontend/vite.config.ts
[p-package]: https://github.com/loso-code/aa-companion-voice-pilot/blob/0191ae9/frontend/package.json
[p-cli-change]: https://github.com/loso-code/aa-companion-voice-pilot/commit/73f6aad
[p-theme]: https://github.com/loso-code/aa-companion-voice-pilot/blob/0191ae9/frontend/src/features/portal/PortalTheme.tsx
[p-theme-tests]: https://github.com/loso-code/aa-companion-voice-pilot/blob/0191ae9/frontend/src/features/portal/PortalTheme.test.tsx
[p-native-theme]: https://github.com/loso-code/aa-companion-voice-pilot/blob/0191ae9/companion-kit/src/uim/theme.ts
[p-native-theme-tests]: https://github.com/loso-code/aa-companion-voice-pilot/blob/0191ae9/companion-kit/tests/uim-theme.test.ts
[p-client]: https://github.com/loso-code/aa-companion-voice-pilot/blob/0191ae9/companion-kit/src/core/client.ts
[p-client-tests]: https://github.com/loso-code/aa-companion-voice-pilot/blob/0191ae9/companion-kit/tests/client-backport.test.ts
[p-reducer]: https://github.com/loso-code/aa-companion-voice-pilot/blob/0191ae9/companion-kit/src/core/reducer.ts
[p-host]: https://github.com/loso-code/aa-companion-voice-pilot/blob/0191ae9/companion-kit/src/uim/host.ts
[p-module-runtime]: https://github.com/loso-code/aa-companion-voice-pilot/blob/0191ae9/companion-kit/src/uim/moduleRuntime.ts
[p-host-hook]: https://github.com/loso-code/aa-companion-voice-pilot/blob/0191ae9/companion-kit/src/react/useUimHost.ts
[p-bridge]: https://github.com/loso-code/aa-companion-voice-pilot/blob/0191ae9/companion-kit/src/uim/bridge.ts
[p-bridge-tests]: https://github.com/loso-code/aa-companion-voice-pilot/blob/0191ae9/companion-kit/tests/uim-bridge.test.ts
[p-adapter]: https://github.com/loso-code/aa-companion-voice-pilot/blob/0191ae9/companion-kit/src/uim/analyze-content-adapter.ts
[p-sources]: https://github.com/loso-code/aa-companion-voice-pilot/blob/0191ae9/companion-kit/src/uim/sourceDisclosure.ts
[p-cockpit]: https://github.com/loso-code/aa-companion-voice-pilot/blob/0191ae9/frontend/src/agent/AgentCockpit.tsx
[p-cockpit-tests]: https://github.com/loso-code/aa-companion-voice-pilot/blob/0191ae9/frontend/src/agent/AgentCockpit.test.tsx
[p-interim]: https://github.com/loso-code/aa-companion-voice-pilot/blob/0191ae9/frontend/src/features/conversations/audioTranscript.ts
[p-normalizer]: https://github.com/loso-code/aa-companion-voice-pilot/blob/0191ae9/backend/agent_assist/live_normalizer.py
[p-submission]: https://github.com/loso-code/aa-companion-voice-pilot/blob/0191ae9/companion-kit/src/uim/toolSubmission.ts
[p-gates]: https://github.com/loso-code/aa-companion-voice-pilot/blob/0191ae9/backend/conversations/gates.py
[p-case-tests]: https://github.com/loso-code/aa-companion-voice-pilot/blob/0191ae9/backend/tests/test_voice_case_creation.py
[p-device]: https://github.com/loso-code/aa-companion-voice-pilot/blob/0191ae9/frontend/src/features/telephony/useTwilioDevice.ts
[p-media]: https://github.com/loso-code/aa-companion-voice-pilot/blob/0191ae9/backend/telephony/media.py
[p-publisher]: https://github.com/loso-code/aa-companion-voice-pilot/blob/0191ae9/companion-agent/manage.py
