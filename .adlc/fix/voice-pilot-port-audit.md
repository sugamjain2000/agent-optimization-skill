# Voice pilot port audit

Every change the voice pilot made between its inherited baseline and its merged
checkpoint now has a checked answer: already in the console, worth porting,
pilot-specific, or unsound. The earlier comparison was not reliable enough to
act on. Adversarial reviews overturned several of its "already in console"
verdicts. The reviews also found console defects the pilot never hit, several
of which a presenter would meet in an ordinary live demo. No code has been
ported, and the voice pilot repository was only read.

The audit initially produced 45 requirement rows. The subsequent decisions and
additions are recorded in [scope](../deliverable/scope.md): 54 selected rows and four
deferred rows, covered by [eleven specs](../spec/README.md#voice-pilot-port-batch).
The findings below remain the audit evidence; the scope owns dispositions.

## Baselines

| | commit | notes |
|---|---|---|
| Pilot inherited baseline | `47911d4e4466f04dc35b096319773044bbc7e857` | Optum source fork, 2026-09-10 |
| Pilot merged checkpoint | `af3b2393e00b7df5bc9391d4176f38608e097e9f` | 2026-09-14; pilot `main` has the same tree |
| Console compared | `16ffaaa` | `integration/followups`: `main` `c581f44` plus a gateway deadlock fix, Replay step controls, and docs |

The pilot's
[changed-file inventory](https://github.com/loso-code/aa-companion-voice-pilot/compare/47911d4e4466f04dc35b096319773044bbc7e857...af3b2393e00b7df5bc9391d4176f38608e097e9f)
has 1,557 paths across 136 non-merge commits.

```bash
git diff --name-status --find-renames 47911d4e4466f04dc35b096319773044bbc7e857 af3b2393e00b7df5bc9391d4176f38608e097e9f
```

## Area records

| area | record | pilot changes | earlier "already in console" verdicts | console defects found |
|---|---|---:|---|---:|
| Companion Kit and Google UI Modules host | [kit.md](voice-pilot-port-audit.md#companion-kit-pilot-changes-against-the-console) | 57 | 44: 41 hold, 2 partial, 1 wrong | 5 |
| Frontend cockpit and hosts | [frontend.md](voice-pilot-port-audit.md#frontend-pilot-changes-against-the-console) | 34 | 14: 10 hold, 3 partial, 1 wrong | 9 |
| Backend and gateway | [backend.md](voice-pilot-port-audit.md#backend-pilot-changes-against-the-console-gateway) | 47 rows, 183 tests | 11: 7 hold, 3 partial, 1 wrong | 26 |
| Docs, knowledge, and tooling | [docs-knowledge-tooling.md](voice-pilot-port-audit.md#docs-knowledge-and-tooling-pilot-findings-against-the-console) | 16 knowledge items, 15 tools, the pilot ledger | 8, not reviewed row by row | 6 docs and checks |
| Planning, reference docs, and build config | [planning-and-config.md](voice-pilot-port-audit.md#planning-reference-docs-and-build-config-pilot-changes-against-the-console) | 109 rows over 174 paths | 29, not reviewed row by row | 8 |

A few defects appear in two records because they cross the Kit, host, and
gateway seams; each pair shares one scope row.

Each record separates four kinds of finding, because later pilot entries often
supersede earlier ones:

- **Historical report:** what a source document or earlier ledger entry said.
- **Observed runtime:** what a live run or capture showed on a given date.
- **Current fix:** code at the checkpoint that changes behavior.
- **Remaining gap:** a problem still open at the checkpoint.

## How it was checked

1. Six area audits read the pilot at both commits and the console, and cited
   lines in both. Every changed path belongs to one area.
2. Adversarial reviews tried to break every Kit, frontend, and backend verdict.
   They ran the console Kit, frontend, and gateway suites, ran pilot tests
   against console code, ran probes against both trees, and ran the Kit replay
   suite on Google's real widget. The docs and planning audits were not
   reviewed row by row; their console claims with the widest effect were
   re-read in console code.
3. Every pilot test added or changed since the baseline was mapped to a console
   test or marked missing, partial, or not applicable: 183 backend, 68
   frontend, and 44 Kit tests.
4. Every pilot commit that touches Kit, frontend, or backend code is cited in a
   record or covered by the test mapping. The remaining commits change
   evidence, planning, Companion content, or tooling, which the docs and
   planning audits read by path.
5. The defects with the widest effect were re-read in console code, or
   reproduced, before being recorded.

## Recommended order

The dispositions are Bobby's. This order puts leaks and silent failures first.

1. **Agent-only data and approvals:** gate tool events reach the caller seat
   with the card reference (`01`); any call of an action completes whichever
   gate is pending and preview tools run without approval (`02`); CONFIRM
   echoes model-invented reserved fields (`03`); the Kit copies raw tool
   results into previews (`14`).
2. **Failures a presenter sees in a normal demo:**
   - live suggestion ratings are always rejected (`40`)
   - a failed agent turn is shown as delivered (`29`)
   - numeric edits in Google's card are dropped (`09`)
   - a final transcript while connecting closes that speaker's audio (`21`)
   - paired voice plays at the wrong rate (`41`)
   - a timed-out summary cannot be retried (`23`) and there is no summary after
     End (`32`)
   - a failed approval blocks its action for the rest of the call (`07`)
   - approvals are offered that can never succeed (`04`, `05`)
3. **Robustness:**
   - End during in-flight setup or send (`22`)
   - lease loss on one failed renewal (`31`)
   - manual audio reconnect (`42`) and closing on media overload (`43`)
   - unbounded microphone prompt (`33`)
   - gates reopened by redelivery (`06`) and duplicate content (`18`)
   - reactive errors that never fail the question (`19`)
   - out-of-order submissions (`24`) and typed turns on voice (`25`)
   - tool callbacks refused by the origin guard (`13`)
4. **Citations:** native article fields and proactive grounding (`16`, `17`).
5. **Hygiene:** the remaining rows.

## Decision topics from the audit

Selected behavior is now recorded in scope. Remaining source questions live in
the corresponding specs; this list preserves where each topic originated.

- **Tool session binding, member lookup contract, and verified member binding:**
  see [backend.md](voice-pilot-port-audit.md#decisions-for-bobby).
- **Reject, native summary answer record, and draining late finals on End:**
  see [backend.md](voice-pilot-port-audit.md#decisions-for-bobby).
- **Fields in Google's tool card, inquiry timeout start, and real-widget checks
  to add:** see [kit.md](voice-pilot-port-audit.md#decisions-for-bobby).
- **Approval retry policy and live workflow capture:** see
  [frontend.md](voice-pilot-port-audit.md#decisions-for-bobby).
- **Controls height, design tokens and style gates, and serving revision
  label:** see [frontend.md](voice-pilot-port-audit.md#decisions-for-bobby).
- **Knowledge publisher, capture scripts, and the design-system copy:** see
  [docs-knowledge-tooling.md](voice-pilot-port-audit.md#testing-and-tooling).
- **Cleanup retry cap, Cloud Run CPU and concurrency record, lint and
  TypeScript strictness, and unresolved pilot gaps:** see
  [planning-and-config.md](voice-pilot-port-audit.md#decisions-for-bobby).

## Corrections to earlier console records

- **[voice-pilot-port-candidates.md](../roadmap/voice-pilot-port-candidates.md):**
  - It compared the pilot only through `73f6aad`; the later commits add the UIM
    replay suite, already present, and pilot-specific work.
  - "Safe edits" is partial: numeric edits are dropped.
  - The acknowledgement-aware composer landed only as refused-draft retention.
  - Voice transcript wiring covers the presenter host, not the paired host.
  - The normalizer link names `middleware/relay/`.
- **Commit `ae5de0d`:** it says cockpit workflow capture goes through the
  gateway. The live host writes to a browser-only store, as `REQ-E3-f` already
  discloses.
- **[optum-leave-behind-extraction.md](../roadmap/optum-leave-behind-extraction.md):**
  its Kit base and controller identity gap is fixed.

## Pilot issues recorded, pilot unchanged

The pilot handoff lists a temporary development password on the
internet-facing single-agent login. The pilot's Companion scripts load a CLI
module the `aa-engineering` skill no longer ships. Its planning also contradicts
its current state in several places. Details are in
[docs-knowledge-tooling.md](voice-pilot-port-audit.md#pilot-defects-recorded-pilot-unchanged)
and [planning-and-config.md](voice-pilot-port-audit.md#pilot-defects-recorded-pilot-unchanged).

## Could not settle without live capture

Each record lists its own open questions. The ones that change priority:

- Whether Google resends a pending confirmation after CONFIRM.
- Whether Dialogflow accepts CONFIRM values over 200 characters.
- Whether live deliveries carry knowledge article fields or guidance grounding.
- Whether Google responds on a voice leg before the call is active.
- How late final transcripts arrive after End.
- The live Cloud Run instance, CPU, and concurrency settings.

---

## Companion Kit: pilot changes against the console

All 57 changes the voice pilot made to its Companion Kit are settled below.
Three of the 44 rows the first audit called "already in console" were wrong or
only partly true, and the check found five console defects in the Kit and its
Google UI Modules host that neither the pilot nor the console had recorded.

- **Pilot:** `companion-kit/` in
  [loso-code/aa-companion-voice-pilot](https://github.com/loso-code/aa-companion-voice-pilot/tree/af3b2393e00b7df5bc9391d4176f38608e097e9f)
  at `af3b239`, compared with its inherited baseline `47911d4`.
- **Console:** `middleware/client/` at `16ffaaa`, plus the cockpit files that
  mount it.
- **How it was checked:** an area audit, then an adversarial review that ran
  the console Kit suite (230 tests), the pilot Kit suite on a byte-identical
  copy (131 tests), the pilot's tests against console code, probe tests against
  both trees, and the Kit replay suite on Google's real widget in both trees
  (3 of 3 scenarios pass in each).

Row kinds follow the [overview](voice-pilot-port-audit.md): historical report, observed
runtime, current fix, remaining gap.

### Console defects found

| id | defect | evidence | recommendation |
|---|---|---|---|
| native-numeric-edits-dropped | Google's tool card sends a numeric-looking edit as a number (`count: 43`). The console host forwards only string values, so Run approves the original value while the card showed the edit. When every edit is dropped, the host calls `onDecideGate` with no edits at all. The pilot forwarded the number. | `middleware/client/src/uim/host.ts:220-227`; gateway accepts strings only, `middleware/gateway/src/companion_gateway/kit/models.py:136-153`; real-widget probe | Port with changes: convert number and boolean edits on `reviewParameters` keys to strings, or refuse the Run with a visible error. Add a real-widget case. |
| summary-fields-editable-and-dropped | The adapter forwards the masked parameter summary into Google's card, where each field shows **Edit parameter**. An edit (`account: 9999`) is sent by the widget and silently dropped by the host. | `middleware/client/src/uim/analyze-content-adapter.ts:100-128`; pilot privacy test `companion-kit/tests/uim-adapter.test.ts:6-48` fails on the console; real-widget probe | Decide with `card-tool-display-contract-adapter`. At minimum make summary values read-only. |
| failed-gate-post-reopens-confirmed-gate | When the stream confirms a gate while its POST is in flight and the POST then fails, the Kit turns the stream's CONFIRMED back into PENDING. The gateway refuses the retry that the reopened Run invites. Present in both repos. | console `middleware/client/src/core/client.ts:1113-1131`; pilot `client.ts:1051`; `middleware/gateway/src/companion_gateway/kit/service.py:627-631` | Decide together with the frontend gate-retry row in [frontend.md](voice-pilot-port-audit.md#frontend-pilot-changes-against-the-console). |
| raw-tool-result-kept-as-preview | `respondToTool` copies the raw, unbounded tool result into `resultPreview` (a probe stored 5,038 characters including an SSN-like value), and the adapter can show it inside Google's card. No live path calls it today. The pilot removed the copy in `979e64d`. | `middleware/client/src/core/client.ts:1153`; adapter `:126` | Port with changes: drop or bound the preview, with a test. Low urgency. |
| capture-ack-throws-on-disabled | The console client throws when workflow capture answers `disabled` or `not_found`; the pilot returns them as acknowledgements and the pilot backend really sends both. | `middleware/client/src/core/client.ts:150-158`; pilot `backend/companion_tools/service.py:273-282,751-775` | Needs Bobby with the workflow capture row in [frontend.md](voice-pilot-port-audit.md#frontend-pilot-changes-against-the-console): normal acknowledgement or error. |

The console README also promises a native Reject button that does not exist
and describes the string-only edit filter as intended behavior
(`middleware/client/src/uim/README.md:81-84`).

### Decisions for Bobby

| id | kind | question | evidence |
|---|---|---|---|
| card-tool-display-contract-adapter | current fix | Which fields reach Google's card: the pilot shows only `reviewParameters` and a bounded receipt; the console also sends the raw preview, tool description, and masked summary. In the pilot a FAILED tool with no error text renders as a success, which the console handles. | pilot `companion-kit/src/uim/analyze-content-adapter.ts:115-121`; console adapter `:100-101,128` |
| inquiry-timeout-start | current fix | When an unanswered question times out. The pilot starts the 40-second wait once the Kit stops generating; the console starts it when the question is asked, so a slow answer at 45 seconds shows "could not answer" and then the answer. The console choice keeps a host without state updates from waiting forever. | pilot `host.ts:115-121,170-177`; console `host.ts:206`; `middleware/client/tests/uim-host.test.ts:158` |
| native-reject-control-absent | remaining gap | Google's v1 cards have Run, Rerun, and Cancel editing, but no Reject. The console gateway answers REJECT with 501. | `docs/reference/google-ui-modules/tools.md:424`; `middleware/client/src/uim/README.md:81` |
| pilot-real-bundle-checks-and-planned-replay-coverage | remaining gap | Which pilot-only real-widget checks to add. The console's opt-in fixture spec already covers edit to HTTP body, Run disabled while pending, Rerun disabled, failed receipt, reply staging, summary, links, collapse, theme with a saved draft, reset, and the 40-second timeout. Missing: native-to-host and System theme, disclosure choice kept across turns, card wrapping, gutter, busy color, inert before authority, keyboard edit and save, duplicate event, failure then retry, proactive chips, title-only source, numeric edit, summary-field edit. | `frontend/acceptance/assist-view-fixtures.spec.ts:71-231`; `companion-kit/testing/uim/capabilities.yaml` |

### Test gaps in the console

The behavior exists in console code and passes when the pilot's test is
rewritten against the Kit; the console has no test of its own.

- **Host lifecycle:** the twelve pilot wrapper cases (delayed answer, late HTTP
  rejection, stale tool actions, same nonce on a new call, late failure on a
  new call, history projected once, unknown start time, participants and voice
  channel, summary delivery). Rewritten as Kit tests they pass on both trees.
- **Failed inquiry settle:** `host.ts:207-210` has no test; only the timeout
  path is tested.
- **React hook:** neither Kit tests `useUimHost`; the stale `onStatus` callback
  after a rerender is real in both.
- **Private tool riding a new card:** a private tool whose answer has not
  arrived rides an unrelated new guidance card in both trees.

### Already in the console

Each row was confirmed by reading both trees and, where noted, by running
tests or probes against both.

| id | kind | what the pilot changed | verification |
|---|---|---|---|
| ck-09-reactive-citation-kind-and-excerpt | current fix | Reactive citations keep excerpt and source kind in state | probe renders identical source cards; label differs (`document` vs `retrieved_context`) |
| guidance-fold-moved-into-kit | current fix | Guidance folding moved into the Kit and shared by React and UIM | identical logic; title-only grouping merges two different cards with the same title in both |
| ck-04-confirm-gate-overrides | historical report | Approval edits travel as `confirmGate` overrides | probe; real-widget test asserts the edited value in the gate body (`assist-view-fixtures.spec.ts:139-158`) |
| duplicate-inflight-gate-rejected | current fix | A second decision while one is in flight is refused | pilot test passes on console; console race test fails on pilot |
| tool-record-receipt-and-review-fields | current fix | `resultReceipt` and `reviewParameters` on tool records | code |
| use-uim-host-react-hook | current fix | React hook for the host with interactivity and theme | code; console is a superset |
| jsdom-dev-dependency | current fix | jsdom for Kit tests | code |
| operation-settlement-lifecycle | current fix | Accepted operations settle: deadlines, disconnect cancel, generation checks | 46 of 47 pilot backport tests pass on console (the other uses a dropped option); console avoids the pilot's stale failed operation after reset |
| wrong-call-envelope-filter | current fix | Envelopes for another conversation are dropped | probe identical |
| terminal-operation-not-revived | current fix | Late submitted or waiting events cannot reopen a finished operation | probe identical |
| gate-failure-selective-restore | current fix | A failed POST restores only its own gate | probe; see the shared defect above |
| client-backport-regression-suite | current fix | Client regression suite | 46 of 47 pass on console |
| controller-authority-headers | current fix | Controller id and epoch on streams and mutations | identical code |
| sse-reconnect-and-replay-cursor | current fix | Bounded reconnect, one owner, replay cursor | identical code |
| bounded-operation-requests | current fix | 40-second deadline, 16 KiB cap, no dispatch after lost authority | identical; console also checks generation in `_post` |
| capture-workflow-step | current fix | Client call for SOP capture | partial: see `capture-ack-throws-on-disabled` |
| tool-decision-error-cleared-on-success | current fix | A successful retry clears the failure banner | same test passes in both |
| receipt-outcome-visible-on-remount | current fix | Receipt-bearing outcomes survive remount | bridge identical |
| ck-01-native-suggested-reply-fills-composer | current fix | Google's suggested reply stages the agent draft | probe; console avoids the pilot's invented suggestion id |
| ck-04-edited-parameters-dropped-on-run | historical report | Ledger row for dropped edits | fix recorded later in the pilot ledger; row still marked open there |
| native-edited-approvals-filtered-by-review-parameters | current fix | Host forwards only `reviewParameters` edits | refuted as sound: see `native-numeric-edits-dropped` |
| bridge-repush-on-receipt-field-error-change | current fix | Push memo includes receipt, review fields, and error | identical code and test |
| ck-08-native-proactive-citations | current fix | Guidance sources become Google grounding chunks | pilot test passes on console; no real-widget test for proactive chips |
| ck-09-private-orphan-tool-routing | current fix | No synthetic Tools card from private tool telemetry | code and test; see test gaps |
| ck-09b-reactive-document-attribution | current fix | Reactive document citations with excerpt | replay scenario passes on the real widget in both |
| ck-10-empty-reactive-thread-for-proactive | current fix | Proactive pushes send an empty reactive thread | identical code and test |
| reactive-approval-visibility | current fix | Reactive NEEDS_CONFIRMATION tools get Run | identical code and test |
| completion-receipts-visible-on-remount | current fix | Receipt-bearing executions pass the filter | identical bridge |
| native-sources-layout-containment | current fix | Source cards wrap inside the column | identical styles; no console overflow check |
| default-collapsed-native-sources | current fix | Reactive Sources start collapsed, choice kept | identical module and test; replay suite checks collapse and expand; depends on Google's rendered DOM |
| projection-waits-once-for-native-listeners | current fix | History projected once after readiness | identical code; see test gaps |
| native-bootstrap-binding-and-summary-delivery | current fix | Participants, start time, summary publish | console also reports summary failures to the widget |
| exclusive-native-assistance-rendering | current fix | UIM mode renders only Google's widget | `frontend/src/cockpit/assist/LiveAssistPanel.tsx:25-31` |
| native-container-alignment | current fix | Google gutter removed, host surface color | identical styles |
| portable-host-extraction-mountuim-useuimhost | current fix | Framework-free `mountUim` and `useUimHost` | corrected: not a strict superset (numeric edits, inquiry timeout); console avoids the pilot's permanent lockout after a failed mount |
| shared-guidance-fold-in-kit | current fix | Guidance fold in the Kit | same as `guidance-fold-moved-into-kit` |
| interaction-authority-kit-guard | current fix | `interactive: false` keeps the widget inert | identical guards and test |
| initialization-readiness-guard | current fix | Inert until the module loads and listeners attach | identical code and test |
| clear-resolved-approval-errors | current fix | A successful decision clears the earlier error | identical; also clears an unrelated inquiry error in both |
| native-approval-submission-lock-busy-style | current fix | Run and Rerun locked during a decision | identical; Run looks clickable between success and completion in both |
| native-parameter-actions-keyboard-reveal | current fix | Edit and Copy revealed on keyboard focus | identical CSS; no console test |
| theme-sync-through-native-settings | current fix | Host theme drives Google's Settings control | identical; Settings stays open if Summary was showing |
| uim-mounting-contract-readme | current fix | Public mounting contract | console README wrong on Reject and edits |
| portable-uim-replay-suite-and-upstream-check | current fix | Real-widget replay suite and asset hash check | files identical; `make kit-uim-smoke` runs it opt-in; `upstream/baseline.json` is `reviewed: false`, so the check exits 2 today |

### Not ported

| id | kind | reason |
|---|---|---|
| ck-09-live-reactive-citations-missing | observed runtime | Cause was CES ingestion metadata, not Kit code; see [docs-knowledge-tooling.md](voice-pilot-port-audit.md#docs-knowledge-and-tooling-pilot-findings-against-the-console) K3. |
| kit-readme-and-upstream-ledger | historical report | Pilot history. The console README could point to UIM mounting and the replay suite. |
| gate-removed-by-execution-key | current fix | The pilot clause deletes an unrelated gate whose key equals a finished execution id; the console removed the clause. |
| summary-request-operation-id | current fix | No caller passes it and neither backend accepts it. |
| transport-query-option | current fix | No pilot client sets it. |
| native-run-rerun-busy-lock | current fix | The pilot enables Rerun on a failed tool but sends nothing when it is clicked; the console keeps Rerun disabled. |
| interaction-authority-portal-lease | current fix | Pilot single-agent lease. |
| voicepages-native-gate-tests | current fix | Tied to the pilot's voice-session routes. |

### Could not settle

- Whether Rerun appears next to a new pending gate on a failed tool: the
  real-widget probe showed neither Run nor Rerun.
- Whether the fixed 1.5-second projection delay is ever too short.
- Theme sync with the Summary tab open, and the hide of up to nine seconds:
  code reading only.

---

## Frontend: pilot changes against the console

All 34 frontend changes from the voice pilot are settled below. The first audit
called 14 of them already in the console; 10 hold, 3 are only partial, and 1 is
wrong. All 13 rows marked pilot-specific are pilot-specific as built, but four
of them carry a reusable fix the console lacks.

- **Pilot:** `frontend/src/` in
  [loso-code/aa-companion-voice-pilot](https://github.com/loso-code/aa-companion-voice-pilot/tree/af3b2393e00b7df5bc9391d4176f38608e097e9f)
  at `af3b239`, compared with its inherited baseline `47911d4`.
- **Console:** `frontend/src/` at `16ffaaa`, with the gateway where a frontend
  claim depends on it.
- **How it was checked:** an area audit, then an adversarial review that read
  both trees and the baseline diff, ran 12 console frontend test files
  (89 tests), and mapped all 68 pilot frontend tests to console tests. The two
  highest-impact defects below were re-read in code afterwards.

### Console defects found

| id | defect | evidence | recommendation |
|---|---|---|---|
| agent-turn-failure-reported-as-delivered | The gateway saves and publishes a turn before it calls Agent Assist. When that call fails with a 5xx status, the console host replays history, finds its own saved turn, and marks it delivered with no notice and no retry. The gateway's own tests show a retry with the same message id would redeliver an unknown outcome. The pilot counts a turn as sent only on the provider's acknowledgement. | `middleware/gateway/src/companion_gateway/presenter/messages.py:716-760`; `frontend/src/hosts/console/useLiveConsole.ts:99-102,540-552`; `middleware/gateway/tests/test_presenter_messages.py:570-626`; pilot `frontend/src/features/portal/VoicePages.tsx:116-144` | Port a fix: a 5xx after save means not delivered, retry an unknown outcome with the same message id, and show a known failure on that message. |
| composer-clears-before-delivery | The composer clears the draft as soon as the message is queued. A definite 4xx after that (422 text too long, 429 rate limit) drops the message and the typed text is gone. | `frontend/src/cockpit/transcript/TurnComposers.tsx:73`; `useLiveConsole.ts:556-560`; `presenter/messages.py:708` | Port with changes after the delivery fix: show sending state, keep focus in the input, clear only after delivery, and never overwrite a newer staged reply. |
| approval-retry-cannot-succeed | After a failed approval, the Kit puts the gate back to pending and shows **Try again**. The gateway replays the recorded failure for that execution on every retry. The console notice shows a generic HTTP status, while the gateway sends different messages for "wait for the tool status" and "request a new proposal". | `middleware/client/src/core/client.ts:1113-1131`; `middleware/gateway/src/companion_gateway/kit/service.py:627-669`; `kit/repository.py:1095-1101` | Needs Bobby: choose one retry policy, then make the Kit, host notice, and banner follow the gateway error code. |
| lease-lost-on-transient-renewal-failure | Any failed lease renewal, including a network blip or 5xx, clears presenter authority. That unmounts the cockpit, closes live audio and the microphone, and resets the message queue. The only test covers a 409. The pilot only showed an error on a failed heartbeat. | `frontend/src/hosts/console/usePresenterSession.ts:164-168`; `ConsoleApp.tsx:62`; `usePresenterVoiceCall.ts:364-372`; `usePresenterSession.test.tsx:96-114` | Port the tolerance: retry transient failures until the lease expires, and end control only on 409 or expiry. |
| summary-unreachable-after-end | The gateway accepts summary and feedback after a call ends, but the console host disables both once End closes the stream, and Google's panel remounts without the summary feature. There is no way to generate a summary after End. `REQ-G17-f` is recorded as not built. The pilot keeps the cockpit, binding, start time, and summary until wrap-up. | `useLiveConsole.ts:673,691`; `middleware/client/src/react/useUimHost.ts:16,34-36`; `middleware/gateway/tests/test_presenter_kit_authority.py:548-578`; `docs/requirements/frontend-requirements.md:309-319`; pilot `VoicePages.tsx:147-160` | Port with changes. |
| microphone-permission-wait-unbounded | The console waits forever for the browser microphone prompt while **Start** stays frozen. The pilot bounds the wait and releases a late grant. | `frontend/src/media/usePresenterVoiceCall.ts:224-235`; `VoiceMediaResources.ts:149`; pilot `frontend/src/features/telephony/useTwilioDevice.ts:14-21,103-106` | Port the deadline only. |
| workflow-capture-silent-no-op | SOP step values typed in the live console go to a client-only store that nothing reads, and the card clears the field. Rewiring the frontend alone would not work: the protected Kit router has no workflow capture route; it exists only on `/api/v1/kit` with pilot headers. `REQ-E3-f` discloses the gap; commit `ae5de0d`'s message overstates it. | `useLiveConsole.ts:712`; `frontend/src/cockpit/assist/proactive/WorkflowCard.tsx:38-39`; `middleware/gateway/src/companion_gateway/kit/presenter_routes.py:214`; `kit/routes.py:151,359-390`; `frontend-requirements.md:227-231` | Needs Bobby as a frontend and gateway change. At minimum fail loudly instead of discarding the value. |
| paired-host-no-interim-text | The paired call host keeps a single interim transcript slot and no component renders it, so paired seats show no live speech text. The presenter host shows both speakers' interim rows. | `frontend/src/media/useVoiceCall.ts:115-123`; `frontend/src/hosts/paired/PairedCallExperience.tsx` | Later: bring the presenter's per-speaker interim rows to the paired host. |
| assist-retry-after-chunk-failure | Google's panel is lazy-loaded. React keeps a failed import, so **Retry assistance** cannot recover a chunk-load failure such as a stale chunk after a redeploy. Reasoned from React's behavior, not reproduced. | `frontend/src/cockpit/assist/LiveAssistPanel.tsx:9` | Optional: tell the agent to reload. |

### Decisions for Bobby

| id | kind | question | evidence |
|---|---|---|---|
| workflow-sop-card-capture-wiring | remaining gap | Wire live SOP capture through the gateway, including a protected route, or make the card fail loudly. Also whether `disabled` and `not_found` capture answers are acknowledgements or errors (see [kit.md](voice-pilot-port-audit.md#companion-kit-pilot-changes-against-the-console)). | defect `workflow-capture-silent-no-op` |
| gate-retry-policy | current fix | One retry policy for failed approvals across Kit, host, and gateway. | defect `approval-retry-cannot-succeed`; [kit.md](voice-pilot-port-audit.md#companion-kit-pilot-changes-against-the-console) `failed-gate-post-reopens-confirmed-gate` |
| cockpit-grid-min-width-and-bounded-controls | current fix | Bound the controls panel height, and drop the 72px minimum beside agent bubbles, without breaking Replay's options popup. Columns are already contained. | `frontend/src/cockpit/CockpitView.tsx:70-78`; `chrome/primitives.tsx:34`; `thread.tsx:600`; roadmap `voice-pilot-port-candidates.md:189` |
| app-owned-gecx-design-tokens-and-style-gates | current fix | Adopt the pilot's token cleanup and Input, Select, and StatusNotice components. The pilot's style gate asserts Dockerfile contents and runs two production builds, which conflicts with the mechanical-checks rule. | pilot `frontend/scripts/style-check.test.mjs`, `style-build.mjs`; [docs-knowledge-tooling.md](voice-pilot-port-audit.md#docs-knowledge-and-tooling-pilot-findings-against-the-console) T8 |
| serving-revision-label | current fix | Show the serving revision in the console header. In the pilot it caught a real deploy fault. | pilot `frontend/src/features/portal/VoiceFrame.tsx:34-36`; `docs/evidence/readiness-release-2026-09-13/README.md` |

### Other port candidates

| id | kind | what to bring | evidence |
|---|---|---|---|
| transcript-human-spacing-overrides | current fix | Remove the 24px margins inherited in the human thread, the 200px placeholder height on agent turns, and cap agent bubble width. Keyed on assistant-ui slot names; add a test. | `frontend/src/design-system-gecx/gecx-theme.css:198,213,237,252`; `thread.tsx:600`; `HumanThread.tsx:8-15`; pilot `frontend/src/styles/app.css:41-61` |
| uim-provider-binding-start-time-summary | current fix | Tests only: an unknown start time sends an empty value, and the voice channel attribute is set. | `middleware/client/src/uim/conversation.ts:13`; `host.ts:98`; `frontend/src/cockpit/assist/uim/UimAssistPanel.test.ts:4-15` |
| ck-06-transcript-theme-aware-scrollbar | current fix | A thin token-colored scrollbar. Scrolling on overflow and color scheme are already present. Cosmetic; can be dropped. | `thread.tsx:203`; `tokens.css:142-143`; pilot `app.css:30-39` |

### Test gaps in the console

- **Native approval after the call ends:** the ended path is refused by the
  gateway and the closed stream, but no console test covers it. The foreign-tab
  case is tested (`ConsoleApp.test.tsx:149`).
- **Ambiguous Start retry:** the cited tests cover message identity and replay
  ownership, not retrying an ambiguous call start with the same key.
- **Inherited font-loading test:** the console lacks the test that every font
  family token is loaded.
- **UIM wrapper cases:** see [kit.md](voice-pilot-port-audit.md#companion-kit-pilot-changes-against-the-console) test gaps.

The frontend review stated there was no test from a native approval event to the
HTTP body. The Kit review corrected that: the real-widget fixture spec asserts
the edited value in the gate body (`frontend/acceptance/assist-view-fixtures.spec.ts:139-158`).

### Already in the console

| id | kind | what the pilot changed | verification |
|---|---|---|---|
| cockpit-assist-failure-isolation | current fix | Assistance crash leaves transcript, composer, and End usable with a local retry | `CockpitView.tsx:100`, `assist/AssistErrorBoundary.tsx:12`, test passes; see `assist-retry-after-chunk-failure` |
| ck-01-suggested-reply-stages-agent-draft | current fix | Google's suggested reply fills and focuses the agent draft without sending | `TurnComposers.tsx:50-59`, `useLiveConsole.ts:688-690`, `middleware/client/src/uim/host.ts:188-199`; console version avoids the pilot's setState in an effect and its wiped draft |
| voice-interim-per-speaker-transcript | current fix | Both speakers' interim rows, settled by server identity | `usePresenterVoiceCall.ts:165-221`, `useTranscriptRuntime.ts:71-74`, `PresenterVoiceConnection.ts:238-250` with tests; do not carry the pilot's text-dedupe fallback |
| uim-panel-thin-host-chrome | current fix | Thin wrapper over the Kit host | `UimAssistPanel.tsx:21-39`, `LiveAssistPanel.tsx:25-31` |
| uim-interaction-authority-host-side | current fix | Panel interactive only for the controlling, active session | foreign tab: takeover boundary `ConsoleApp.tsx:62`; ended call: gateway closes the presenter stream (`presenter/authority.py:55-56`), which ends readiness |
| ck-04-native-edited-parameters-host-path | current fix | Native Run edits reach the gate route | partial: string edits reach the route (`host.ts:216-235`, `useLiveConsole.ts:706-711`, real-widget test), numeric edits are dropped; see [kit.md](voice-pilot-port-audit.md#companion-kit-pilot-changes-against-the-console) |
| uim-theme-sync-host-binding | current fix | Panel follows the console theme and reports native changes | `LiveAssistPanel.tsx:24,30`; Kit `theme.ts` identical |
| ck-06-portal-theme-persistence | current fix | Light, dark, or system theme set before mount and remembered | `frontend/src/cockpit/chrome/ConsoleTheme.tsx:7-65` with tests; console default is light, pilot default dark |
| sources-default-collapsed-host-side | current fix | Native Sources start collapsed | same unit test in both repos; depends on Google's rendered DOM |
| ck-02-reset-guarantees-idempotent-create-and-remount | current fix | Ambiguous create retried with the same key; cockpit keyed by session | code `useLiveConsole.ts:410-434,715-718`; see test gaps |
| guidance-feed-fold-single-copy | current fix | Guidance folding lives in the Kit | identical logic |

### Not ported

| id | kind | reason | reusable piece |
|---|---|---|---|
| voice-end-cleanup-and-automatic-wrap | current fix | Twilio hang-up and automatic wrap-up | summary after End: `summary-unreachable-after-end` |
| twilio-softphone-device-and-readiness | current fix | Twilio device registration and presence; in the pilot one failed or stalled phone heartbeat ends a live call | microphone deadline: `microphone-permission-wait-unbounded` |
| chat-test-customer-utility-and-call-log | current fix | Pilot customer chat page and call log | per-message "sending" and "not delivered" state: fold into `agent-turn-failure-reported-as-delivered` |
| portal-shell-auth-revision-and-session-feedback | current fix | Pilot sign-in, identity polling, feedback dialog | serving revision label: decision above |
| ck-02-chat-entry-resume-back-to-portal | current fix | Pilot portal navigation; the console already blocks navigation during a live call | none |
| ck-02-end-restarts-chat-in-place | current fix | Pilot chat restart; chat End sends no controller, and the browser proof expects text that no longer exists | none |
| single-agent-workspace-gate | current fix | Single-agent occupancy; in the pilot a 401, 409, or 20 seconds of failed checks unmounts the workspace and ends any active call | none |
| idle-portal-placeholder-cockpit | current fix | Pilot idle cockpit; it leaves Google's panel interactive against a route that does not exist | none |
| fixed-synthetic-caller-member-context | current fix | Fixed synthetic caller | none |
| retire-per-card-feedback-controls | current fix | Product choice; the console keeps and tests per-card feedback | none |
| frontend-build-config-and-legacy-contract | current fix | Pilot build detached from its legacy OpenAPI contract | none |
| retired-legacy-surfaces-and-cockpit-footer | current fix | Deletions of pilot surfaces | none |
| smoke-session-kit-fetch-adapter | current fix | Pilot polling adapter that re-ingests every event every second | none |

Pilot changes the audit tables did not cite carry nothing reusable:
`tool-fallback.tsx` and `attachment.tsx` are token swaps, `tool-group.tsx`
collapses its staggered animation delays (a small visual regression), and
`markdown-text.tsx` changes inline code size.

Do not carry these pilot patterns: setState inside the composer effect, focus
loss after every send, the text-based interim dedupe, and orchestration files
excluded from strict type checking (`VoicePages`, `ChatTestPage`,
`MemberContext`, `useSmoke` in pilot `frontend/tsconfig.strict.json`).

### Could not settle

- On-screen effect of the unbounded controls, spacing, and scrollbar
  differences; no browser was used.
- How often a turn is misreported as delivered in live use; the defect is shown
  in code and gateway tests, not in logs.
- Whether one transient renewal failure loses the lease in practice.

---

## Backend: pilot changes against the console gateway

The pilot's backend fixes were checked row by row and then test by test,
because its session runtime tests encode failures seen against live Agent
Assist, CES, and Pub/Sub. The audit's "already in console" verdict held for
most rows, but one was wrong. Two port verdicts were corrected: one pilot rule
is unsafe to port, and one change needs Bobby. The review found console
defects the pilot never had to face, concentrated in tool approvals.

- **Pilot:** `backend/` in
  [loso-code/aa-companion-voice-pilot](https://github.com/loso-code/aa-companion-voice-pilot/tree/af3b2393e00b7df5bc9391d4176f38608e097e9f)
  at `af3b239`, compared with its inherited baseline `47911d4`.
- **Console:** `middleware/gateway/src/companion_gateway/` (written `gw/`
  below) and `middleware/gateway/tests/` (`gwt/`) at `16ffaaa`.
- **How it was checked:** an area audit of 47 rows; an adversarial review with
  in-memory probes, re-run afterwards; and a test-by-test mapping of all 183
  pilot backend tests added or changed since the baseline, running the
  relevant console gateway tests (see [Test mapping](#test-mapping)). The new
  defects with the widest effect were re-read in code afterwards.

### Console defects found

#### Approvals and tools

| id | defect | evidence | recommendation |
|---|---|---|---|
| gate-tool-events-reach-caller | Gate tool events (running, failed, completed) are stored with no audience, and no audience means every seat. The completed event carries the tool result and a receipt with the card reference, so the caller's screen can receive agent-only data. Every other Kit and provider event is agent-only. Reproduced with an in-memory probe. | `gw/kit/repository.py:1041-1056,1126-1137`; `gw/kit/gate_completion.py:104-150`; `gw/runtime/store.py:33-39`; `gw/events/stream.py:152-157`; `gw/calls/routes.py:409` | Port a fix: store gate tool events for the agent only, with a test per state. |
| any-call-completes-pending-gate | Gate completion is keyed by conversation and action, not by the approval. Any call of that action completes whichever gate is pending, approved or not, and the preview tool runs without an approval check. | `gw/companion_tools/service.py:156-177,197-230`; `gw/kit/gate_completion.py:44-54,88-155`; `gw/companion_tools/routes.py:149-163` | Port with changes: bind completion to the approved execution and require that approval before a gated tool runs. |
| confirm-echoes-model-parameters | CONFIRM sends back whatever parameters the model proposed, including values the model invents for reserved fields such as the session header and confirmation reference. Pilot captures show models fill these even when optional. | `gw/kit/service.py:637-650`; `gw/provider_events/normalizer.py:732-759`; pilot `companion-kit/docs/upstream-notes.md:509-513` | Port with changes: one case-insensitive reserved-key list, stripped from the stored gate record and the CONFIRM parameters for every gated action. |
| executed-values-not-bound | Tool callbacks never compare executed values with approved values. Edited values pass with only a key-shape and 200-character check, so blank values are accepted. | `gw/kit/models.py:136-153`; `gw/companion_tools/service.py:204-230` | Port with changes: reject blank edits and require executed values to equal approved ones. Take editable fields from configuration. |
| long-values-silently-dropped | CONFIRM parameter building drops any value over 200 characters and still offers the gate, so the agent approves a partial set. The pilot has the same mismatch in the other direction (2000 allowed in review, 200 at capture). | `gw/provider_events/normalizer.py:744-755`; pilot `backend/agent_assist/live_normalizer.py:184-194,345-346` | Port with changes: one length limit end to end; fail closed instead of dropping. |
| failed-approval-blocks-action | The pending-gate lock for an action is released only by the console's own tool route or a definite CONFIRM HTTP failure. A FAILED or CANCELLED from Google never releases it, so if CES never reaches the route, every later proposal of that action gets 409 `GATE_ACTION_PENDING` for the rest of the call. | `gw/kit/gate_completion.py:152`; `gw/kit/repository.py:1034-1039,1140` | Port a fix: release the lock on a terminal provider state. |
| confirm-parameter-limit-mismatch | The normalizer keeps up to 32 CONFIRM parameters and says it mirrors the client, but the Dialogflow client rejects more than 10. A proposal with 11 to 32 parameters is offered and always fails locally. | `gw/provider_events/normalizer.py:727`; `gw/provider/dialogflow.py:53,430-431` | Port a fix: one shared limit. |
| any-needs-confirmation-shows-confirm | Every `NEEDS_CONFIRMATION` tool becomes an actionable gate, including unknown actions, an answer record from another project, and tools the console does not run. Probed. | `gw/provider_events/normalizer.py:1174-1194`; `gw/provider_events/repository.py:445-512` | Port with changes: offer Confirm only for configured, runnable actions on this conversation. |
| redelivery-reopens-gate | Gate records are written before the duplicate-delivery check and each write overwrites state, so a redelivered older message makes a finished proposal pending again; the Kit re-adds it. Probed: after COMPLETED, a replay re-emitted `gate.pending`. | `gw/provider_events/application.py:356-365`; `gw/provider_events/repository.py:481-500,774`; `middleware/client/src/core/canonical-reducer.ts:354-357` | Port with changes: write gate records after the duplicate check; terminal and application-observed states never go backwards. |
| gate-stuck-after-non-provider-error | A non-provider error after the gate is recorded (binding lookup, transient Firestore error) leaves the running placeholder with no failure, and retries answer "submitted" without sending. Low likelihood. | `gw/kit/service.py:638-669`; `gw/kit/provider.py:96-107` | Port a fix: record the failure. |
| tool-binding-fallback-silent | When CES sends a placeholder session header, the gateway silently maps it to the current call, and its identity probe reports success on that fallback, so a missing session is never visible. | `gw/companion_tools/repository.py:81-102`; `gw/companion_tools/service.py:97-101` | Port with changes: log every fallback by header class, never the value, for both known placeholders. The binding policy is a decision below. |
| tool-callbacks-refused-with-origin | The browser-origin guard runs before tool authentication and exempts only the provider push path. A tool callback carrying any `Origin` header gets 403 before its token is checked. Probed. | `gw/main.py:363-366` | Port a fix: exempt tool callback paths so they reach their own authentication. |

#### Provider events and citations

| id | defect | evidence | recommendation |
|---|---|---|---|
| native-article-fields-missing-live | The live normalizer reads only `title`/`displayTitle` and `uri`/`url` and skips untitled sources, so Agent Assist's `knowledgeArticleTitle` and `knowledgeArticleUrl` never appear. The other normalizer that reads them only runs with fixtures. | `gw/provider_events/normalizer.py:508-513`; `gw/provider/normalizer.py:64-70`; `gw/main.py:224-231`; field names in `middleware/client/docs/console-adoption-gap-analysis.md:63` | Port, using UIM's "Article" label when a URL exists without a title. |
| proactive-grounding-rejected | `groundingMetadata` is not an allowed guidance key, so a guidance card carrying it is flagged unsupported and the agent sees a "cannot display yet" notice. | `gw/provider_events/normalizer.py:118-133,1129-1130,1195-1203` | Port the behavior with the console's guarded citation parsing, capped at 50 sources; the Kit adapter side is already present. |
| duplicate-content-new-delivery | The same content under a new Pub/Sub message id is appended again, giving duplicate guidance and tool rows and a second `gate.pending` on replay. Probed. | `gw/provider_events/repository.py:774-785` | Port with changes: deduplicate surfaces by content identity, not only message id. |
| unbound-conversation-retries-forever | In Firestore mode an unbound conversation in the same project (for example on a shared topic) gets 503 until Pub/Sub gives up. | `gw/provider_events/repository.py:1296-1297,1441-1443`; `gw/runtime/composition.py:854-856` | Low: bound the retry or acknowledge unknown conversations. |

#### Calls, media, and summaries

| id | defect | evidence | recommendation |
|---|---|---|---|
| final-transcript-while-connecting-closes-media | A call stays connecting until both media legs are ready. A final transcript on the first leg hits the call-state policy, which raises a retry error inside Google's stream reader; the reader treats it as a stream failure and closes that participant's media. Reproduced; the close is from code reading. The console test sends its final only after both legs connect. | `gw/calls/repository.py:980-986,1801-1810`; `gw/calls/provider_ingress.py:128`; `gw/provider_events/application.py:277-281`; `gw/media/provider_stream.py:347-350`; `gw/media/service.py:261-268` | Port with changes: accept or hold transcripts and suggestions while connecting. Leave the pilot's Twilio buffering behind. |
| end-during-pending-turn | End does not wait for a turn still being sent to Agent Assist. Ending mid-send completes the Google conversation under that turn, which can then fail or miss the summary. | `gw/calls/service.py:865-906,1033-1060`; `gw/calls/repository.py:1249-1359` | Port with changes: refuse or defer End while a turn is in flight. |
| summary-timeout-blocks-retry | A summary whose provider outcome is unknown stays waiting, and a second summary request for the call gets 409 `SUMMARY_ALREADY_REQUESTED`. The Kit stops its spinner after 40 seconds, but no summary can be requested again. | `gw/kit/service.py:429-434,946-959`; `gw/kit/repository.py:450-455` | Port with changes: expire an unknown summary to failed and allow a retry. |
| message-and-inquiry-overlap | Messages and inquiries use separate process locks, so a question can reach Agent Assist out of transcript order. There is no cross-instance fence. | `gw/presenter/messages.py:695-704`; `gw/calls/messages.py:555-566`; `gw/kit/service.py:174,199` | Port with changes: one in-flight provider submission per conversation. |
| firestore-mode-blocking-reads | In Firestore mode the audio handler runs a blocking authority read on the event loop every second, and every provider response, interim ones included, does a blocking call read. Memory mode, the default, is unaffected. | `gw/media/service.py:560,935,1093-1123`; `console.config.toml:82` | Later: move these reads off the event loop before running Firestore mode. |
| setup-race-orphans-conversation | End during a provider setup that has not finished claims cleanup at once. Cleanup completes the deterministic conversation name and treats 404 as done, and the late setup finish is then refused, so a conversation created after cleanup is left live and never completed. The reconcile window (10 seconds) is also shorter than the setup timeouts (30 and 180 seconds). From code reading; no console test drives End during a live setup. | `gw/calls/repository.py:840-841,1328-1344`; `gw/calls/service.py:1033-1062`; `gw/provider/dialogflow.py:528-534,697-704`; `gw/calls/models.py:91` | Port with changes: End, reset, and reconcile wait for or fence an in-flight setup. |
| typed-turns-accepted-on-voice-calls | The gateway accepts typed customer and agent turns on a voice call; only the UI hides the composer. A direct POST puts unspoken lines into the voice transcript and into Agent Assist. | `gw/presenter/messages.py:521-534`; `gw/calls/messages.py:490-503`; `frontend/src/hosts/console/ConsoleApp.tsx:73-83` | Port a fix: refuse typed turns on voice calls at the gateway. |
| reactive-error-does-not-fail-inquiry | An error delivered for the agent's question, pushed or inside the query's own response, never fails that operation: pushed statuses are always proactive, and the inquiry provider drops inline suggestion results. The Kit shows "could not answer" after 40 seconds instead of the error. | `gw/provider_events/normalizer.py:903-913`; `gw/provider_events/repository.py:1390-1429`; `gw/kit/provider.py:32-53` | Port with changes: fail the correlated operation on a reactive error. |
| provider-client-not-closed | Each voice stream start and each rotation creates a new Dialogflow client that is never closed, so channels accumulate on a long-lived instance. | `gw/media/provider_stream.py:194-196,250-256` | Low: close or reuse the client. |

The Kit client already fails any submitted or waiting operation after
40 seconds (`middleware/client/src/core/client.ts:31,580-588`), so a lost
inquiry answer does not spin in the UI; the gateway itself records no deadline.

#### Workflows

| id | defect | evidence | recommendation |
|---|---|---|---|
| workflow-steps-not-enforced | Capture validates only the variables in the current request and has no active-step check; completing step two first marks step one done. A changed retry of a finished step returns the old record with a fresh "advanced" acknowledgement. `complete_workflow` trusts the model's last step and ignores `call_ref`, so an early close marks every step done and a foreign `call_ref` returns completed. Probed. | `gw/companion_tools/service.py:274-333,383-425`; `gw/companion_tools/repository.py:133-180` | Port with changes: partial capture, active-step check, 409 on a changed retry, early close limited to finished steps. Leave the pilot's amount rule behind. |

### Decisions for Bobby

| id | kind | question | evidence |
|---|---|---|---|
| ck-03-tool-binding-fail-closed | current fix, remaining gap | Whether tools fail closed when CES does not send the real session. The pilot fails closed only for approved writes, where the session is injected at CONFIRM; its reads use a fixed-caller bypass, so porting fail-closed alone would break console reads. CES does not supply an exact mapping for model-initiated calls. | `gw/companion_tools/repository.py:81-102`; pilot `backend/conversations/tools.py:134-163,313-329`; pilot `upstream-notes.md:90,527-535` |
| ck-05-lookup-input-contract | remaining gap | Whether member lookups need a verified input contract. Console reads use whatever member ID the model supplies. | `gw/companion_tools/service.py:5-11,103-134`; pilot `upstream-notes.md:92` |
| operator-member-binding-lock | current fix | Whether the console needs a verified member per conversation that approvals bind to and tools enforce. Six pilot tests depend on it; the console has no such concept. | pilot `backend/tests/test_voice_smoke_gates.py`, `test_voice_smoke_tools.py` |
| local-gate-reject-without-provider-cancel | current fix | What Reject means. The console returns 501; the pilot dismisses locally while Google keeps the proposal pending and Companion is never told. Google's native card has no Reject. | `gw/kit/service.py:554-564`; pilot `backend/conversations/gates.py:228-235` |
| native-summary-keeps-provider-answer-record | current fix | Whether native summary feedback needs Google's real answer record. The console's local key is deliberate; the pilot stores the raw summary branch unvalidated. | `frontend/src/cockpit/assist/uim/UimAssistPanel.tsx:24-29`; pilot `backend/conversations/service.py:611-616` |
| voice-hangup-drain-before-provider-complete | current fix | Whether End waits a bounded time for late final transcripts before completing Google. Dropping late deliveries after End is deliberate, tested console policy; the pilot's drain is tested only with fakes. The stream-close change has no value without it. | `gw/calls/provider_ingress.py:82-95`; `gwt/test_provider_terminal_ingress.py:403,433,450`; pilot `backend/telephony/media.py:114-125,353-407` |
| ck-07-success-record-with-error-field | current fix | Default is not to port. The pilot rule would mark `{"errorMessage": ...}` and `{"status": "FAILED"}` as completed; its only test case is invented. The console fails closed on purpose and tests it. At most, allow a narrow explicit-success exception after capturing a real payload. | `gwt/test_provider_events_normalizer.py:439-455`; pilot `backend/tests/test_live_normalizer.py:462-472` |

### Other port candidates

| id | kind | what to bring | evidence |
|---|---|---|---|
| known-outcome-completion-receipts | current fix | Receipts only for configured known outcomes instead of the generic "Tool completed." Fix `gate-tool-events-reach-caller` first. | `gw/provider_events/normalizer.py:683-689`; `gw/kit/gate_completion.py:105-109` |
| provider-finished-is-not-local-cleanup | current fix | Handle `CONVERSATION_FINISHED` through the call-state policy so it cannot act after a local End. Low value. | `gw/provider_events/normalizer.py:991-995`; `gw/calls/provider_ingress.py:82-95` |
| provider-request-failure-diagnostics | current fix | Log only operation, status, and failure type. The console log includes up to 300 characters of Google's error, which in a probe contained member text and resource names. | `gw/provider/dialogflow.py:125-129,302-311` |
| per-inquiry-citation-boundary-counts | current fix | Content-free counts of answer, tool, and rendered sources per inquiry. Optional; it counts a shape nobody has observed. | `gw/provider_events/normalizer.py:284-308` |
| serving-revision-visible | current fix | Expose the serving revision to testers. See [frontend.md](voice-pilot-port-audit.md#frontend-pilot-changes-against-the-console). | none in the gateway |
| named-firestore-database | current fix | Require a named Firestore database instead of `(default)`. Low. | `gw/config.py:182-222` |
| call-record-setup-diagnostics | current fix | Keep the setup or stream stage, a safe status code, an incomplete-transcript flag, and per-leg audio counts on the call record. Today a failed start records only `uncertain` and the failure codes are discarded. | `gw/calls/repository.py:885-888`; `gw/calls/service.py:970`; `gw/media/service.py:790` |
| tools-ready-before-voice-availability | current fix | Start voice only when the profile's Companion tools are served or explicitly off. Low. | `gw/runtime/composition.py:661-663` |
| tool-history-details | current fix | Stamp `executedAt` on provider tool records and stop re-emitting an unchanged tool state on every delivery. Minor. | `gw/provider_events/normalizer.py:1175-1182`; `gw/kit/gate_completion.py:148` |

### Already in the console

| id | kind | verification |
|---|---|---|
| ck-07-ces-error-content-normalizes-failed | current fix | the console rule covers everything the pilot rule does; `gw/provider_events/normalizer.py:618-626,705-722`, test `:414-437` |
| reactive-citation-source-kind | current fix | `gw/provider_events/normalizer.py:464-478`; label `document` instead of the pilot's `retrieved_context` |
| case-review-fields-projection | current fix | configuration-driven projection (`gw/config.py:36-47`); see `long-values-silently-dropped` |
| gate-dedupe-and-frozen-approved-values | current fix | `gw/kit/repository.py:994-1030`, tests in `gwt/test_uim_contract.py` and `gwt/test_kit_contract.py`; stricter than the pilot because it never resends CONFIRM; a concurrent click is untested |
| provider-setup-reconciliation | current fix | partial: holds for a sequential ambiguous create (`gw/provider/dialogflow.py:548-605,664-695`), not for End or reconcile during a live setup; see `setup-race-orphans-conversation` |
| ces-token-audience-per-operation | current fix | `gw/companion_tools/auth.py:100-134` |
| push-exact-anchor-park-and-correlate | current fix | partial: exact anchors, rejected foreign anchors, and no acknowledgement on store failure are tested, but the console asks Pub/Sub to retry instead of parking, with no expiry; see `duplicate-content-new-delivery`, `unbound-conversation-retries-forever`, and `push-for-unregistered-message-retries` in [planning-and-config.md](voice-pilot-port-audit.md#planning-reference-docs-and-build-config-pilot-changes-against-the-console) |
| workflow-capture-route-inherited | current fix | `gw/kit/service.py:672-760`; see `workflow-steps-not-enforced` |
| speaker-interim-transcript-persisted | current fix | the console sends interim text to both seats without storing it; the pilot rewrites a session document up to 750 KB per interim result |
| audio-hot-path-without-per-frame-db-read | current fix | partial: no per-frame read, but see `firestore-mode-blocking-reads` |
| early-provider-final-before-answer-callback | current fix | refuted: see `final-transcript-while-connecting-closes-media` |

### Not ported

| id | kind | reason |
|---|---|---|
| ck-03-tool-receives-literal-placeholder | observed runtime | Evidence for the binding decision; facts in [docs-knowledge-tooling.md](voice-pilot-port-audit.md#docs-knowledge-and-tooling-pilot-findings-against-the-console) K5. |
| gka-end-user-metadata-context-ingestion | current fix | Ingestion never reached tool parameters, and pilot setup fails hard if that call fails. |
| single-synthetic-caller-fixed-reads | current fix | Fixed synthetic caller. |
| synthetic-follow-up-case-tool | current fix | Pilot case tool; its generic guarantees are in the approval defects above. |
| portal-origin-guard-callback-allowlist | current fix | Pilot portal regex; the generic guarantee is `tool-callbacks-refused-with-origin`. |
| text-and-voice-session-runtime | current fix | Pilot JSON store and portal sessions; its generic guarantees are split into the defects above. |
| twilio-inbound-transport | current fix | Twilio offer, answer, signatures, and audio format. |
| ten-minute-audio-cap-no-rotation | remaining gap | Pilot Twilio stream limit. |
| judge-retired | current fix | Pilot removed its judge. |
| feedback-archive-and-header-feedback | current fix | Pilot feedback export and header form. |
| read-only-call-log | current fix | Pilot call log. |
| sole-agent-auth-workspace-gate | current fix | Single-agent sign-in and workspace lease. |
| backend-consolidation-refactors | current fix | Module moves. |

### Pilot code not to carry

- `except Exception: pass` around CONFIRM turns definite 4xx errors into
  "unknown" and resends them with no log (`backend/conversations/gates.py:280-284`).
- Guidance citation parsing calls `.get` on unchecked input, so one malformed
  `groundingMetadata` drops the whole delivery (`live_normalizer.py:401-402`,
  `conversations/push.py:228-233`).
- A later provider FAILED overwrites an application-completed or rejected gate
  with no error text (`gates.py:83-99,132-142`).
- Gate capture raises 503 inside the push transaction once 64 gates exist, so
  that delivery fails on every retry (`gates.py:174-175`).
- `confirmation_ref` authorizes more than once (`gates.py:330,387`).
- Near its storage cap the pilot drops events silently while push still returns
  204 (`conversations/service.py:52-58`, `push.py:161-179`).
- `emit_unique` hides any repeat of an identical event, including recurring
  status notices (`push.py:269-281`).
- The session classifier misses the observed `gka_end_user_metadata`
  placeholder (`conversations/tools.py:51-57`).
- The fail-closed read tests cover routes the deployed toolset does not call;
  live reads use the demo routes.
- The hang-up drain has no deadline: if the media worker is lost, End retries
  forever, Google is never completed, and the workspace stays taken. The drain
  tests use a fake client.
- An expired answer completes Google while a delayed setup is still pending;
  with 404 treated as done, a later create is orphaned.
- A participant mismatch raises inside Google's stream reader and ends that
  speaker's stream.
- A deterministic parameter-shape failure is marked retryable.
- Call history returns 503 permanently once more than 1000 sessions exist.
- The catalog gate is a query tag or cookie, which is obscurity rather than
  access control.

### Test mapping

Every pilot backend test added or changed since the baseline (183 tests) was
mapped to console code and tests. Every missing or partial guarantee that
matters is a defect or decision above. Not applicable means the guarantee
exists only because of a pilot choice: Twilio signing and TwiML, the fixed
caller, single-agent occupancy, pilot authentication, feedback export, call
log, or the retired judge.

| console verdict | session runtime suites (72) | normalizer, live runtime, Twilio, and smaller suites (111) |
|---|---|---|
| tested | 24 | 33 |
| code, no test | 2 | 6 |
| partial | 23 | 24 |
| missing | 20 | 11 |
| not applicable | 3 | 37 |

The first group is `test_voice_smoke*.py`, `test_voice_case_creation.py`, and
`test_citation_diagnostics.py`. The second is `test_live_normalizer.py`,
`test_live_companion_runtime.py`, the three `test_twilio_voice_*.py` files, and
the workflow, staleness, lifespan, catalog gate, tenancy, portal, caller,
workspace, call log, feedback, export, and judge suites. Modified files whose
only change was formatting or import paths were confirmed as such.

### Could not settle

- Whether Google resends `NEEDS_CONFIRMATION` after CONFIRM, or FAILED after the
  tool route succeeded; this sets the severity of `redelivery-reopens-gate`.
- Whether Dialogflow accepts CONFIRM values over 200 characters, and what CES
  does when CONFIRM omits a proposed parameter.
- Whether Dialogflow deduplicates a resent CONFIRM by request ID.
- How late final transcripts arrive after half-close, and whether Google's audio
  stream errors when its conversation is completed first.
- Whether native summary feedback uses the answer record.
- Whether live deliveries ever carry filled `knowledgeSources` or guidance
  grounding; the field names are confirmed only against the protos.
- The console's Cloud Run instance count, which the memory store and process
  locks assume is one, and its Pub/Sub backoff and dead-letter settings.
- Whether CES sends an `Origin` header on tool calls.
- Whether a manual summary is also published to Pub/Sub.
- Whether Google responds on a leg while the call is still connecting, and how
  the client reconnects after the resulting media close.
- Whether a Pub/Sub push can carry a message the console never registers, such
  as a voice turn, which would retry until retention.
- Whether stream rotation at 14 minutes holds under load.

---

## Docs, knowledge, and tooling: pilot findings against the console

The pilot's written record holds more reusable value than its scripts. Sixteen
knowledge items and fifteen tools were compared with the console and the
`aa-engineering` skill. Six console docs or checks state something the pilot
proved wrong or is simply broken; most knowledge belongs in the skill, and
none of the pilot's tooling should be copied as is.

- **Pilot:** `companion-kit/docs/upstream-notes.md`, `docs/tool-calling-investigation/`,
  `docs/evidence/`, `docs/archive/worklogs/`, `UAT/`, `.adlc/spec/`,
  `companion-agent/`, `testing/`, `browser-runner/`, `scenario-runner/`,
  `style-system/`, `design-system/`, and `deployment/` in
  [loso-code/aa-companion-voice-pilot](https://github.com/loso-code/aa-companion-voice-pilot/tree/af3b2393e00b7df5bc9391d4176f38608e097e9f)
  at `af3b239`.
- **Console:** `demo-build/`, `docs/`, and `repo-tooling/` at `16ffaaa`.
- **Skill:** `loso-builds/skills/engineering/aa-engineering/`.
- **How it was checked:** an area audit; the console-side claims in the first
  table were re-read in the console tree afterwards.

Platform facts below come from dated pilot captures and supplied reports. They
describe what was observed on those dates, not a guarantee of current Google
behavior. Carry conclusions only: the pilot's supplied source reports quote
internal service names and change numbers that must not be copied.

### Console docs and checks to correct

| id | problem | console evidence | recommendation |
|---|---|---|---|
| K5 session-context-claims | The example tool schema says CES injects the real session into `X-CES-Session-Id`. Pilot captures show the built-in `$context.session_id` sends the literal `tool-execution-session-id`, a custom `$context.variables.*` expression drops the header, and `gka_end_user_metadata` ingestion does not reach tool parameters. Console docs also contradict each other on whether a flag avoids this. The gateway maps the placeholder to the current call, which hides the problem (see [backend.md](voice-pilot-port-audit.md#backend-pilot-changes-against-the-console-gateway)). | `demo-build/demo-example/03-build/live-companion/configure/tools-app/toolsets/cymbal_health_context/open_api_toolset/open_api_schema.yaml:7-10`; `docs/reference/qa-log.md:60,151`; `docs/requirements/provider-contract.md:236-241` | Correct the docs; the gateway fallback is a decision in [backend.md](voice-pilot-port-audit.md#backend-pilot-changes-against-the-console-gateway). Changing `docs/requirements/` needs Bobby. |
| K7 card-action-runs-before-approval | The card approval pattern says the operation "ran far enough to build the preview" before approval. A `NEEDS_CONFIRMATION` tool has not run. | `demo-build/demo-example/reusable-assets/cymbal-health/tools/card-action-confirm-gated.md:65-68` | Correct the doc. |
| K10 native-uim-controls | The Kit README promises a native Reject. Google's v1 card has Run, Rerun, and Cancel editing, where Cancel editing only discards an unsaved edit. The docs also lack the single-line editor and hover-only parameter buttons, and `UIM-70` in the QA log is stale. | `middleware/client/src/uim/README.md:81`; `docs/reference/qa-log.md:129` | Correct the README and the Google UI Modules reference. |
| K11 sync-timeout-still-delivers | `UIM-44` says the answer is ready when the call returns. A synchronous `analyzeContent` can time out while the reactive answer still arrives by Pub/Sub. | `docs/reference/qa-log.md:154` | Add the timeout case. |
| K13 missing-provisioning-skill | Five console files send readers to a `provisioning-agent-assist` skill that is not installed. The real home is `aa-engineering` (`capabilities/`, `references/resource-contracts.md`). | `demo-build/03-build/live-companion/configure/README.md:39`; `configure/knowledge/README.md:18`; `docs/reference/qa-log.md:76`; `docs/requirements/provider-contract.md:503`; `middleware/replay/recording-shapes/evidence/contracts/tool-contract.md:502` | Point to `aa-engineering`. |
| T9 theme-drift-check-dead-path | The repository check compares the vendored GECX theme with a path under `loso-builds/loso-skills/skills/ui-design/`, which no longer exists, so the check always skips. The theme now lives under `loso-builds/skills/visual-design/gecx-design/assets/theme`. | `repo-tooling/checks/check-repository.sh:170-181` | Fix the path, or delete the check. |

The earlier comparison in `.adlc/roadmap/voice-pilot-port-candidates.md` also
links the normalizer under `middleware/relay/`, now `middleware/gateway/`, and
the opt-in real-widget fixture config
(`frontend/playwright.assist-view-fixtures.config.ts`) has no npm script or
Make target.

### Reusable knowledge

| id | knowledge | console carries | skill carries | where it belongs | recommendation |
|---|---|---|---|---|---|
| K1 companion-authoring-lessons | Which Companion field controls what; a guidance push sends the whole skill list; actions show nearly verbatim; overarching guidance is rejected above 500 tokens; overlapping conditions compete; unavailable tools are enforced with flags, not prose; a search call does not make a rigid action use its result; stop blind prompt edits after a few tries; an OpenAPI description must list returned fields or the model may skip the read | partial (`configure/guidance/README.md`, `push/README.md`) | mostly; missing the unconsumed search and returned-fields lessons | skill `capabilities/companion/guidance.md` and `tools.md`, linked from the console guidance README | port with changes |
| K2 knowledge-qualification-sequence | Map questions to passages; import is not indexing; test the native tool headlessly (`apps:retrieveToolSchema`, `apps:executeTool`) before any conversation; classify empty result, excerpt fallback, wrong source, and grounded answer; then Companion, then the UI with a person | missing; the console review step is a firing smoke | partial; missing the headless tool step and result classes | skill `capabilities/grounding.md`, linked from the console knowledge README | port with changes |
| K3 ces-citation-source-metadata | For inline documents, CES reads a literal `structData.url`, not the mapped URI; Cloud Storage ingestion supplies a URI; Agent Assist drops chunks missing URI, title, or text; fix at ingestion and verify native chunks first | missing | core rule only; missing the chunk-drop rule and the Cloud Storage difference | skill `grounding.md`, with a pointer in the console knowledge README and article template | port with changes |
| K4 ces-datastore-tool-settings | GET omits defaults; below the grounding threshold the tool returns snippets; text settings apply unless the channel is telephony, so a phone call does not prove audio settings; snippet count did not cap chunks; a custom text summary broke citations; a search engine cannot use a store already used by a chat engine | missing | missing | skill `grounding.md` or `provisioning.md` | port with changes (skill) |
| K5 ces-session-context | See the corrections table | contradictory | partial | skill `tools.md`, plus console corrections | port with changes |
| K6 openapi-id-token-audience | CES ID tokens for OpenAPI toolsets use the operation URL as audience | present | partial | console | already in console |
| K7 proposal-first-approvals | Propose with business arguments only; no app-owned headers required at proposal; models invent reserved values even when optional, so strip them server-side; confirm with the provider answer record and reviewed edits; freeze approved values; no native Reject | partial, and contradicted by the card approval doc | yes; missing "invented even when optional" | skill; console doc corrected | port with changes |
| K8 client-function-conclusions | Reactive client functions are rejected; a proposal lacks action, state, and per-tool answer record; required confirmation gives no pending state; a canonical key result is used on the next turn, not by automatic guidance; direct CES `runSession` resumes; parked | missing (roadmap mention only) | partial | skill `tools.md`; nothing in the console until decided | port with changes (skill) |
| K9 tool-lifecycle-and-completion | Selection, execution, result, continuation, publication, and rendering are separate; COMPLETED is not business success; never manufacture answer records | partial | yes | skill | do not port |
| K10 uim-v1-native-behaviour | See the corrections table | mostly | partial | console Google UI Modules reference | port with changes |
| K11 pubsub-delivery-and-capture | Tool-bearing answers arrive on Pub/Sub; observe with a temporary independent subscription; an empty inline body is not "no suggestion"; a timed-out synchronous call can still deliver | partial | mostly; missing the timeout case | skill `capabilities/conversations.md`, plus the console `UIM-44` clause | port with changes |
| K12 verification-boundaries | Import, tool creation, native retrieval, Companion output, and human acceptance are separate proofs; readback is not behavior; a single-page fallback returns 200 for any URL | partial | yes | skill | do not port |
| K13 provisioning-skill-pointer | See the corrections table | wrong pointer | `provisioning.md` exists | console docs | port with changes |
| K14 knowledge-content-provenance | Keep procedures, product rules, and account facts separate; provenance and hashes outside indexed prose | partial | yes | skill | do not port |
| K15 publisher-readback-lessons | Narrow update masks with readback; a partial update is live state; a timed-out write may have applied; readback omits nested false flags, so normalize defaults | mostly (guidance-only schema avoids flags) | mostly; missing nested-default omission | skill `capabilities/companion/configuration.md` | port with changes (skill) |
| K16 skill-source-map-refresh | The skill pins the console at an old commit with `middleware/relay/` and the pilot at `0191ae9` | n/a | stale | skill `references/sources.md` | port with changes (skill) |

### Testing and tooling

| id | tool | console equivalent | recommendation |
|---|---|---|---|
| T1 browser-runner | Two-context Playwright driver for paired seats, retired by the pilot | paired and presenter acceptance specs | already in console |
| T2 scenario-runner | Two-seat API driver; capture, schema, and validator kept in `testing/replay` | headless acceptance in the gateway; `demo-build/04-review/live-companion.md` | already in console |
| T3 isolated-native-uim-browser-checks | Real Google bundle through the pilot Kit with a mock client | partial; see [kit.md](voice-pilot-port-audit.md#companion-kit-pilot-changes-against-the-console) decisions | needs Bobby |
| T4 hosted-live-browser-checks | Hosted readiness, chat reset, forced 503 retry, real phone calls | live acceptance targets | do not port |
| T5 local-portal-browser-checks | Fake-provider checks of pilot portal flows; several scripts are stale | presenter and paired specs | do not port |
| T6 uim-inspection-helper | Reads Google tool history through the DOM | none; low value | do not port |
| T7 kit-uim-replay-smoke-suite | Real-widget replay of three conversations plus asset hash check | `middleware/client/testing/uim/`, `make kit-uim-smoke` | already in console |
| T8 style-gate-kit | Source style rules, compiled CSS audit, retirement ledger | partial (`check-repository.sh` hex and font-size rules) | needs Bobby |
| T9 gecx-design-system-copy | Vendored GECX design system 1.9.1 | console theme 1.8.1; drift check dead (see corrections); the skill bundle is 1.11.0 | needs Bobby |
| T10 companion-publisher-tests | Offline publisher safeguards | `push/tests/test_sync.py` and related tests; neither covers nested defaults | already in console |
| T11 knowledge-corpus-publishers | Discovery Engine provisioning, import, hash-guarded source URIs, native tool probes | missing; hardcoded IDs, `assert` checks, order-coupled pairing | needs Bobby (skill script candidate) |
| T12 isolated-companion-capture | One isolated conversation with a temporary Pub/Sub subscription | partial (`docs/research/reactive-companion/` probes) | needs Bobby (skill script candidate) |
| T13 uat-utterance-runner | Operator-paced utterance injection into live pilot chat | human-led review docs | do not port |
| T14 replay-capture-and-scenario-schema | Capture normalizer, schema, validator | `middleware/replay` | do not port |
| T15 deployment-files-and-container-check | Pilot Cloud Build, tools app, profile, Firestore rules | `make deploy`, `demo-build/05-deploy` | do not port |

### Pilot ledger, reconciled

Later ledger entries supersede earlier ones; this table names where each
settles. Rows marked with an area file are decided there.

| pilot entry | kind | superseded by | settled in |
|---|---|---|---|
| CK-01 native suggested reply fills composer | current fix | portable host extraction entry | [kit.md](voice-pilot-port-audit.md#companion-kit-pilot-changes-against-the-console) |
| CK-02 portal navigation and chat end returning to portal | current fix | chat reset in place | [frontend.md](voice-pilot-port-audit.md#frontend-pilot-changes-against-the-console), not ported |
| CK-02 chat reset in place | current fix | proof stale after `325a9e2` | [frontend.md](voice-pilot-port-audit.md#frontend-pilot-changes-against-the-console), not ported |
| CK-03 tool receives placeholder, not the conversation | observed runtime, remaining gap | stateless tool tactics; single synthetic caller | [backend.md](voice-pilot-port-audit.md#backend-pilot-changes-against-the-console-gateway), decision |
| CK-04 edited parameters dropped | historical report | native edited tool approvals (`331b431`) | [kit.md](voice-pilot-port-audit.md#companion-kit-pilot-changes-against-the-console) |
| CK-05 member ID input contract | remaining gap | partly the single synthetic caller | [backend.md](voice-pilot-port-audit.md#backend-pilot-changes-against-the-console-gateway), decision |
| CK-06 theme toggle and scrollbar; Google theme separate | current fix | theme sync workaround (`54a832c`) for the Google part | [frontend.md](voice-pilot-port-audit.md#frontend-pilot-changes-against-the-console), [kit.md](voice-pilot-port-audit.md#companion-kit-pilot-changes-against-the-console) |
| CK-07 CES error content becomes FAILED (`df15253`) | current fix | none | [backend.md](voice-pilot-port-audit.md#backend-pilot-changes-against-the-console-gateway) |
| CK-08 native proactive citations (`50f88cd`) | current fix | none | [backend.md](voice-pilot-port-audit.md#backend-pilot-changes-against-the-console-gateway), [kit.md](voice-pilot-port-audit.md#companion-kit-pilot-changes-against-the-console) |
| CK-09 private and orphan tool routing | current fix | none; the ID is reused below | [kit.md](voice-pilot-port-audit.md#companion-kit-pilot-changes-against-the-console) |
| CK-09 reactive document attribution | current fix | none | [kit.md](voice-pilot-port-audit.md#companion-kit-pilot-changes-against-the-console) |
| CK-10 empty reactive thread for proactive pushes | current fix | none | [kit.md](voice-pilot-port-audit.md#companion-kit-pilot-changes-against-the-console) |
| Companion guidance versions 3 to 16 | current fix (content) | each later version | not ported; lessons in K1 |
| Workflow disabled and partial publish recovery | current fix | v10 | lessons K1 and K15 |
| SOP knowledge collection and customer KB ingestion | current fix (content) | none | not ported; method K2, K3; tooling T11 |
| Proposal-first schema with optional header | current fix | none | K5, K7; [backend.md](voice-pilot-port-audit.md#backend-pilot-changes-against-the-console-gateway) |
| Strip model reserved fields | current fix | none | [backend.md](voice-pilot-port-audit.md#backend-pilot-changes-against-the-console-gateway) |
| Client function investigation | observed runtime | parked | K8 |
| Card tool display contract, native edited approvals, reactive approval visibility, application-owned receipts, interaction authority, readiness guard, clear resolved errors, native approval usability | current fix | none | [kit.md](voice-pilot-port-audit.md#companion-kit-pilot-changes-against-the-console), [backend.md](voice-pilot-port-audit.md#backend-pilot-changes-against-the-console-gateway) |
| Theme sync through native Settings | current fix (workaround) | supersedes the Google outer-theme gap | [kit.md](voice-pilot-port-audit.md#companion-kit-pilot-changes-against-the-console) |
| UIM replay smoke suite (`cf92972`) | current fix (tooling) | none | T7 |
| Single workspace entry guard (`2bccf08`) | current fix | none | [frontend.md](voice-pilot-port-audit.md#frontend-pilot-changes-against-the-console), not ported |

### Pilot defects recorded, pilot unchanged

The pilot is not modified by this audit. These are recorded so a later pilot
session can decide on them.

- **Companion CLI path:** the pilot's publisher, knowledge, capture, and policy
  scripts load `aa_companion.py` from the `aa-engineering` skill, which now
  ships `companion_cli.py`. Only `companion-agent/manage.py` accepts `--cli`,
  so the other live commands fail as shipped.
- **Readback of nested false flags:** the pilot publisher's exact readback
  never matches a YAML that sets a nested flag to `false`; this caused the v9
  publish failure and has no test.
- **Stale ledger front matter:** the upstream notes header, deployed revision,
  fix-table statuses, and work order still read as current; the ID `CK-09`
  names two different fixes.
- **Stale counts and statuses:** `UAT/README.md` gives 98 utterances where the
  corpus has 96; `.adlc/spec/card-tool-actions.md` and `docs/evidence/README.md`
  name superseded releases.
- **Supplied source reports:** kept verbatim under
  `docs/tool-calling-investigation/sources/` and `history/`; they quote internal
  names and should be reduced to conclusions before the pilot is shared.

### Could not settle

- Current Google behavior for the `structData.url` parser, readback omitting
  false flags, the 500-token limit, reactive client function rejection, audio
  versus text setting selection, the synchronous timeout case, and the search
  and chat engine restriction. All come from dated pilot captures or supplied
  reports.
- Whether a required header filled by `$context.session_id` lets a native
  proposal through in the console example; that tools app has never been
  provisioned.
- Whether the pilot publisher works with the renamed CLI module; the functions
  it needs still exist.

---

## Planning, reference docs, and build config: pilot changes against the console

The pilot's deleted planning held fixes the console never received. Several
were built in the inherited code before the fork, then deleted along with the
paired-browser voice transport. The console still runs that transport without
them, so their source is the pilot baseline, not the checkpoint. The pilot's
cleanup also dropped open problems without a fix or a successor entry.

- **Pilot:** `.adlc/`, top-level `docs/`, `docs/reference/`, `docs/archive/`,
  `customer-deliverables/`, `customer-inputs/`, and build configuration in
  [loso-code/aa-companion-voice-pilot](https://github.com/loso-code/aa-companion-voice-pilot/tree/af3b2393e00b7df5bc9391d4176f38608e097e9f).
  Pilot baseline paths are marked `47911d4:`.
- **Console:** `16ffaaa`.
- **How it was checked:** an area audit of the 174 changed paths no other area
  covered (109 rows). The three console defects with the widest effect were
  re-read in code afterwards, and the feedback defect was validated against the
  gateway model.

### Console defects found

| id | defect | evidence | recommendation |
|---|---|---|---|
| live-feedback-rejected | Every suggestion rating from the live console fails. The Kit sends `turnIndex: lastCommittedTurnIndex`, which starts at -1 and is advanced only by the legacy reducer, never for `companion_event_v1` events. The gateway's feedback model requires a turn index of 0 or more, so the request fails validation; the gateway's own test sends 7. The inherited pilot fix relaxed the floor. | `middleware/client/src/core/client.ts:1291`; `middleware/client/src/core/canonical-reducer.ts:32`; `middleware/client/src/core/reducer.ts:185-197`; `middleware/gateway/src/companion_gateway/kit/models.py:122`; `middleware/gateway/src/companion_gateway/kit/presenter_routes.py:389`; `frontend/src/hosts/console/useLiveConsole.ts:691-705` | Port a fix: send a valid index or omit it, with a Kit test on the `companion_event_v1` path. |
| paired-playback-wrong-rate | Paired voice plays the peer's 16 kHz frames one sample per output sample into an audio context running at the device rate, with no resampling. On a 48 kHz device that is three times the speed and pitch. The inherited pilot code fixed this with a streaming resampler and tests, validated on a live run. Found in code; confirm by listening. | `frontend/src/media/VoiceMediaResources.ts:53,205-213`; `frontend/src/media/worklets/playback.worklet.ts:35-40`; `frontend/src/media/playbackBuffer.ts:52`; `frontend/src/media/pcm.ts:3,28-42`; pilot `47911d4:frontend/src/media/worklets/playback.worklet.ts:13-39`, `47911d4:frontend/src/media/pcm.test.ts:67-81` | Port: resample to the device rate, with the pilot's test cases. |
| voice-socket-manual-recovery | Paired and presenter voice wait for a manual **Reconnect audio** click after every retryable drop and every socket replacement, including the routine 55-minute rotation. Closes use the bare code 1000. The inherited pilot code reconnected automatically after 1, 3, and 8 seconds and named the cause with close codes 4000 to 4004. | `frontend/src/media/useVoiceCall.ts:128-144`; `frontend/src/media/VoiceMediaConnection.ts:19,385,394-404`; `frontend/src/media/usePresenterVoiceCall.ts:199-214`; pilot `47911d4:frontend/src/media/useVoiceCall.ts:60,135-145,210-247` | Port with changes. |
| media-overload-closes-call | When the provider audio queue (about one second) fills, the gateway closes the media socket with 1011 instead of shedding audio. The inherited pilot sheds the oldest audio with an audit; its evidence records three live calls lost this way. | `middleware/gateway/src/companion_gateway/media/registry.py:22,77-83,350-369`; `media/routes.py:186-193`; `media/presenter_routes.py:248-255`; pilot `47911d4:backend/media/registry.py:24,88-89,481-503` | Port with changes. Decide with the unresolved stall after reconnect. |
| push-for-unregistered-message-retries | The gateway answers a push naming a message it never registered with 503 and waits on Pub/Sub redelivery, with no parking, expiry, or cap. Anchors are registered only for voice deliveries, agent text, and Kit inquiries. The inherited pilot acknowledged every push, parked unanchored ones, and expired them visibly. | `middleware/gateway/src/companion_gateway/provider_events/repository.py:1440-1443`; `provider_events/application.py:146-183,272-305`; `provider_events/routes.py:151-153` | Port with changes; see `unbound-conversation-retries-forever` in [backend.md](voice-pilot-port-audit.md#backend-pilot-changes-against-the-console-gateway). |
| html-entrypoints-cached | Only `/` is served with `Cache-Control: no-cache`. `/index.html`, `/join.html`, `/replay.html`, and the other HTML entrypoints get no cache header, which is the stale-HTML-after-deploy problem the pilot named. | `middleware/gateway/src/companion_gateway/main.py:445-450`; pilot `docs/voice-pilot-migration.md:97` | Port with changes: no-cache on every HTML entrypoint, with a test. |
| unhandled-error-response | Only request validation errors have a handler. Any other unhandled error returns a plain 500 without the correlation header; the traceback is still logged. | `middleware/gateway/src/companion_gateway/main.py:203-220,385-390` | Low: add a catch-all handler with a stable code. |
| message-sends-serialize-across-calls | One process-wide lock is held across the synchronous provider call for every message, so sends in different calls wait on each other. | `middleware/gateway/src/companion_gateway/calls/messages.py:555-566,620`; `presenter/messages.py:695-704` | Decide with `message-and-inquiry-overlap` in [backend.md](voice-pilot-port-audit.md#backend-pilot-changes-against-the-console-gateway). |

### Decisions for Bobby

| id | question | evidence |
|---|---|---|
| cleanup-retry-attempt-cap | Cap provider and media cleanup retries with an exhausted state; the console retries an `uncertain` cleanup without a counter. | `middleware/gateway/src/companion_gateway/calls/repository.py:1361-1395` |
| caller-playback-burst-telemetry | Send shed telemetry for the 500 ms playback shedding the console already does. | `frontend/src/media/playbackBuffer.ts:4-49` |
| provider-stream-stall-after-reconnect | Investigate stalls of 10 seconds or more after a media reconnect, never investigated in the pilot. | pilot `47911d4:.adlc/roadmap/provider-stream-stall-after-reconnect.md` |
| call-end-summary-tab | Switch the assist panel to Summary once when the call ends. | pilot `frontend/src/cockpit/assist/AssistPanel.tsx:52-61` |
| cloud-run-cpu-and-concurrency | Record the live service's CPU throttling and concurrency settings; background tasks (deadlines, media cleanup, the controller) starve if CPU is request-only. Neither setting is in git. | `repo-tooling/deployment/deploy.sh:21-26`; `docs/guides/deployment.md:25-27` |
| adc-runbook-note | Note that application default credentials and gcloud credentials expire independently. | pilot `docs/runbook.md:21-72` |
| companion-card-language | Adopt the principle that Companion card text must not name internal tools; the pilot's language test reads a legacy file. | pilot `backend/tests/test_companion_guidance_language.py:17-22` |
| eslint-and-strict-typescript | Adopt the pilot's consistent type imports, `no-explicit-any` as an error, and `exactOptionalPropertyTypes` with `noUncheckedIndexedAccess`; the shared trees fail the stricter flags today. | pilot `frontend/eslint.config.js:20-40`; pilot `frontend/tsconfig.strict.json:3-30` |
| message-end-race | Trace whether the console's idempotent resubmit covers a message orphaned by End. | `middleware/gateway/src/companion_gateway/calls/messages.py` |
| stale-active-call | Whether a console call can stay active forever, as the pilot mitigated but never explained. | pilot QA-28 |
| caller-style-tool-firing | Retrieval and tool firing varied with caller style and between runs; the tuning was never verified. | pilot `47911d4:.adlc/work/qa-log.md` QA-13, QA-16 |

### Deleted planning, reconciled

| pilot item | kind | disposition at checkpoint | console |
|---|---|---|---|
| ingest-ack-and-park | current fix | built before the fork, rebuilt in the checkpoint push route | missing: `push-for-unregistered-message-retries` |
| suggestion-orphans-second-class | current fix | kept | already in console |
| kit-stream-error-hygiene | current fix | kept | already in console; the stream end reason is not logged |
| voice-socket-auto-recovery | current fix | transport deleted | missing: `voice-socket-manual-recovery` |
| voice-call-quality (playback upsampling) | current fix | transport deleted | missing: `paired-playback-wrong-rate`; provider send coalescing is present |
| voice-media-resilience | current fix | kept in the retained host; Twilio path degrades visibly | missing: `media-overload-closes-call` |
| one-way-audio-16k-context | current fix | transport deleted | already in console |
| mic-silent-watchdog-oversensitive | current fix | transport deleted | not applicable: the console has no silence detection |
| sync-firestore-event-loop | current fix | kept | already in console for tool and push routes; see `firestore-mode-blocking-reads` in [backend.md](voice-pilot-port-audit.md#backend-pilot-changes-against-the-console-gateway) |
| decouple-transcript-from-suggestions | current fix | re-coupled by design in the pilot text utility | partial: `message-sends-serialize-across-calls` |
| lifecycle-events-subscription | current fix | finished events treated as an anomaly | [backend.md](voice-pilot-port-audit.md#backend-pilot-changes-against-the-console-gateway) `provider-finished-is-not-local-cleanup` |
| pubsub-first-architecture | historical report | the "shipped" claim is false at the checkpoint | already in console: one pipeline for inline and pushed events |
| kit-feedback-turn-index (QA-24) | current fix | kept | missing: `live-feedback-rejected` |
| ces-session-placeholder and workflow-ref enum (QA-01, QA-30, QA-32) | current fix | kept | already in console |
| workflow capture and step UI | current fix | partly built | [frontend.md](voice-pilot-port-audit.md#frontend-pilot-changes-against-the-console) and [backend.md](voice-pilot-port-audit.md#backend-pilot-changes-against-the-console-gateway) workflow rows |
| cleanup-retry-attempt-cap, message-end-race, stale-active-call | current fix, remaining gap | retained host only | decisions above |
| provider-setup-uncertain-commit, reconciliation-writes-every-active-call | remaining gap | open in the retained pilot host | already avoided in the console |
| bounded-shutdown-media-drain | remaining gap | never built in the deployed pilot | already in console; the direction is console to pilot |
| provider-stream-stall-after-reconnect, caller-playback-burst-shed, caller-style tool firing | remaining gap | dropped while open | decisions above |
| guided-sop-workflow-context-error | remaining gap | workflow tools disabled in Companion v9 | not ported: Companion content |
| knowledge-document-resolution | historical report | still gated | not ported: see [docs-knowledge-tooling.md](voice-pilot-port-audit.md#docs-knowledge-and-tooling-pilot-findings-against-the-console) K2, K3 |
| policy-search-not-firing, companion content QA entries | current fix | fixed by Companion content | not ported |
| paired room flows, durable tester identity, IAP operator portal, suggestion feedback and judge, browser runner, test plans | historical report | superseded by the single-agent portal | not ported |
| retained host authentication and proxy trust | remaining gap | dormant in a host the deployed runtime does not mount | not ported; a trap if the legacy Dockerfile is used again |

### Build config and gates

| pilot change | console | recommendation |
|---|---|---|
| ESLint type-import and `no-explicit-any` rules | partial | decision above |
| Strict TypeScript flags on pilot-owned files | missing | decision above |
| Vite build variants, Twilio SDK dependency, removed OpenAPI client | not applicable | do not port |
| Style gates and CI Docker job | partial; the Docker job conflicts with the mechanical-checks rule | see [docs-knowledge-tooling.md](voice-pilot-port-audit.md#docs-knowledge-and-tooling-pilot-findings-against-the-console) T8 |
| Deny-list `.dockerignore` and `.gcloudignore` | console uses a stronger deny-all list | already in console |
| Local operator login script, Dockerfile entrypoint, removed `.firebaserc` | not applicable | do not port |

### Pilot defects recorded, pilot unchanged

- **Temporary password on the public login:** the pilot handoff lists the
  internet-facing single-agent login as still using a temporary development
  password (`docs/pilot-handoff.md:12-22`).
- **Revision not tied to a commit:** revision 00041 was deployed from an
  uploaded working tree with no commit (`docs/voice-pilot-current-state.md`).
- **Planning contradicts state:** `.adlc/roadmap/ROADMAP.md` shows client
  functions running although they are parked, and the inbound run record still
  describes revision 00015. The cleanup ledger claims follow-ons were
  consolidated, but the dropped items above have no successor.
- **Vacuous test:** the voice test isolation check asserts a `main` module that
  no longer exists (`backend/tests/test_voice_test_isolation.py:15-16`).
- **Stale target:** `make sweep` reads a data model the deployed runtime no
  longer writes.
- **Stale hash pins:** 9 of 12 requirement files pin a source hash that no
  longer matches after path-only edits.
- **Stale docs:** a retained Kit integration doc says the gate route returns
  501, `AGENTS.md` still names revision 00014 and the old CLI, and
  `docs/runbook.md` cites a `backend/browser-runner` that does not exist.

The console's own `.adlc/assessment/optum-leave-behind-extraction.md:21` still
lists the relative Kit base and controller identity gap, which the console has
since fixed (`middleware/client/src/core/client.ts:229-240,653-667`).

### Could not settle

- Whether the playback rate, media overload closes, and feedback failures show
  up in live use; all three come from code, and the feedback failure from the
  gateway model.
- The live Cloud Run CPU throttling and concurrency settings of either service.
- Whether real console voice traffic produces pushes naming unregistered
  messages.
- Whether revision 00041's uploaded source matches commit `2bccf08`.
