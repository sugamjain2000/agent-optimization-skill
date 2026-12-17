# Companion Replay requirements

**Companion Replay** has its own requirements and completion status for the
service, player, authoring and replay integration in Demo Console and EXEC.
Companion Kit supplies the shared canonical interfaces. Demo Console also
supports the full live runtime; its obligations are tracked separately.

This register is the acceptance authority for Replay, replacing the four EXEC
replay specifications as the active requirements source. Those documents remain
design background. The [run](../../.adlc/work/companion-replay/BUILD.md) orders the
work; Replay requirement status lives only here. Live runtime and general Kit
requirements stay in the [frontend](frontend-requirements.md),
[gateway](gateway-requirements.md) and [provider](provider-contract.md) registers.
Their completion is tracked independently; shared dependencies are referenced
without copying their requirements into this table.

Cockpit presentation is defined only in the [shared cockpit requirements](cockpit-presentation.md).
Older linked acceptance evidence may show the former floating controls and blackboard panel.

## Reading and completing the table

Each descriptive handle is stable and can be cited in a change, test, or review.
F means functional; NF means nonfunctional. EARS uses **WHEN** for a trigger,
**WHILE** for a state, **IF / THEN** for an unwanted condition, **WHERE** for an
optional configuration, and a bare **SHALL** for a standing obligation.
An owner is the repository responsible for delivering the row, even when shared
code serves both applications. `Both` means eventual acceptance covers both
repos. EXEC adoption is implemented after the upstream compatibility gate; its
remaining acceptance is tracked separately. The two state columns keep their acceptance independent. For a Both row,
the Console state covers the upstream implementation and a standalone consumer
proof; the EXEC state covers actual adoption in EXEC.

| State | Meaning |
|---|---|
| Proposed | Candidate extension awaiting product acceptance; excluded from the existing implementation finish until accepted. |
| Not built | No accepted implementation of the complete behavior. |
| Partial | Some code or proof exists; the row's stated scope is unfinished. |
| Built | Implementation and automated checks exist; required acceptance remains. |
| Blocked | A named missing prerequisite prevents completion; available work can still proceed. |
| Deferred | Work belongs to the later EXEC adoption phase and is excluded from the Console finish. |
| — | This repository does not own acceptance of this row. |
| Verified | Every acceptance condition in the row passed in its stated scope, with evidence tied to the candidate. |

**Verification cleared 2026-09-15.** The browser suites behind the earlier
Verified states were removed from the repository, so every Verified state here
dropped to Built. The notes column records what was run at the time. Rows are
re-verified under the work system: a named check, then a Verified line on the
row (`/Users/loso-mac/devdrive/Projects/tooling/loso-builds/work-system/standards/verification.md`).

**Demo Console requirements complete means every applicable Console state is
Verified.** Proposed extensions are not yet applicable; Deferred EXEC rows are
excluded from that finish. Full two-repository
completion later requires the EXEC states to be Verified as well. Built is not
complete. Replay verification means exercising the actual replay environment;
it does not require making a live Agent Assist call. Rows concerning customer
capture require their separately named CES/Dialogflow proof. Full live Companion
runtime acceptance belongs to its own registers and is excluded from Replay
completion totals.
Unit tests and an unchanged golden do not prove migrated stories or EXEC
integration. Rows may be removed or narrowed only through an explicit product
decision recorded here; an unsupported feature cannot silently become optional.

The expanded contract mappings pass technical acceptance; final human UI/content
review remains open. The earlier
`a28a253f5bb43e62d31809109c8225cf7b1a7256` baseline does not prove new mappings.

Historical baseline: CONSOLE `94a73bcdafdcfc681349f62c860f62ed19aec5aa` and the
EXEC `acf576709b757d3f4d63a67b87fa2afef6fde4d3` on `click-thru-steps`.
That capture/compiler handoff is pushed; its [run][exec-run] records the
remaining downstream adoption. Revalidate affected Verified rows
when code, the recording contract, admitted shapes, or Google CDN assets change.
For each completion, record candidate SHA, command or rehearsal, artifact and
result in the evidence cell or a linked durable evidence record. A test path
alone identifies coverage, not a successful run of a future candidate.

## Evidence reconciliation — 2026-09-07

Bobby directed a search for shapes and wire contracts saved by earlier Demo
Console sessions. That recovered the `docs/reference/google-ui-modules/` source research and live
rendering proof, the closed provider-schema answers, and existing Kit-owned
state contracts. “Blocked until real” excludes invented provider capabilities;
it does not require every supported authored frame to originate in one saved
canonical conversation. The initial six-recording-only admission rule was too
narrow. Source-confirmed contracts and documented real-component observations
are evidence, with their own provenance and limits.

Recording imports still require exact reviewed bytes. Contract-backed authored
stories remain labelled scripted, and never claim to be provider captures or
real business writes. New mapping code and actual-component verification are
implementation work, not proof that the earlier feature was unknown. Replay and
live-runtime acceptance remain separate.

## Replay interfaces and application support

| Handle | Type | EARS requirement | Owner | Console state | EXEC state | Evidence and acceptance remaining |
|---|---|---|---|---|---|---|
| shared-source | F | Companion Replay SHALL consume the Kit-owned canonical contract, reducer and module adapter and provide one supported service/player distribution from Demo Console's repository for both replay hosts. | CONSOLE |Built | — | Standalone service, exact Kit DTO projection and 69-file host profile pass vendor checks and isolated wheel startup with no full gateway or Google installation. |
| console-replay-mode | F | WHEN the operator selects Replay in Demo Console, the console SHALL load a recording and expose the shared playback controls and both React and Google UI module views without requiring the full gateway. | CONSOLE |Built | — | Dedicated Replay entrypoint, Console discovery and explicit scripted labels pass host tests and compiled-service browser acceptance. Full Console composition has five passing tests. |
| explicit-mode-boundary | F | WHEN a host selects Replay, it SHALL use the Replay entrypoint and keep replay state, commands and errors isolated from live runtime sessions. | CONSOLE |Built | — | Dedicated Replay entrypoint, Console discovery and explicit scripted labels pass host tests and compiled-service browser acceptance. Full Console composition has five passing tests. |
| exec-replay-only | F | WHILE EXEC displays Agent Assist, EXEC SHALL use only Companion Replay and SHALL keep the preceding CES or Dialogflow customer session independent of that selection. | EXEC | Deferred | Built | Replay-only Agent Assist is implemented, old machinery removed and selected-only transport bindings tested. The four actual customer transport/modality rehearsals remain. [EXEC adoption proof][exec-proof]. |
| independently-consumable-service | F | Companion Replay SHALL expose compilation, validation and immutable recording delivery without requiring live gateway startup, provider configuration or a mock Dialogflow API. | CONSOLE |Built | — | Standalone service, exact Kit DTO projection and 69-file host profile pass vendor checks and isolated wheel startup with no full gateway or Google installation. |
| no-live-fallback | F | IF replay loading, validation or module rendering fails, THEN the host SHALL show the failure and a supported retry or renderer choice without switching to live runtime or a legacy player. | Both |Built |Built | Validated-loader failures and retry are covered by the EXEC host tests; actual shared Google failure/recovery remains covered upstream. No legacy fallback remains. [EXEC adoption proof][exec-proof]. |
| names-and-provenance | F | The applications SHALL label replay as scripted playback, retain Agent Assist as the workspace name, and identify Companion Replay separately from the full Companion runtime in developer documentation and package metadata. | Both |Built |Built | Pack descriptors, small Replay label/saved UUID, scripted transcript and developer ownership documentation are present in both actual EXEC renderers. [EXEC adoption proof][exec-proof]. |

## Recording delivery and deterministic playback

| Handle | Type | EARS requirement | Owner | Console state | EXEC state | Evidence and acceptance remaining |
|---|---|---|---|---|---|---|
| selected-pack-readiness | F | WHEN a pack or explicit demo library is configured, the Replay service SHALL validate and compile every included story before reporting readiness and SHALL serve only that configured set. | CONSOLE |Built | — | 120 Replay tests pass selected-pack isolation, compile-once readiness, invalid late beats and identity changes for authored bytes, contract, catalog and delivered compiler output. Browser controls issue no further API calls. |
| immutable-artifact | F | WHEN a host requests the selected story, the Replay service SHALL return the same immutable canonical recording for the same authored content, contract revision and shape catalog revision. | CONSOLE |Built | — | 120 Replay tests pass selected-pack isolation, compile-once readiness, invalid late beats and identity changes for authored bytes, contract, catalog and delivered compiler output. Browser controls issue no further API calls. |
| strict-recording-boundary | F | WHEN a recording enters playback, the player SHALL validate envelope and payload kinds, timestamps, conversation identity, sequence order, checkpoint targets and complete event coverage before enabling navigation. | CONSOLE |Built | — | Service/compiler and client validation suites pass malformed envelope, unsupported shape, bounds, identity, checkpoint coverage and invalid final-beat rejection. Unreviewed imports fail before readiness. |
| canonical-prefix-state | F | WHEN a checkpoint is selected, the shared player SHALL derive its complete assist and chrome state from exactly the canonical event prefix through that checkpoint. | CONSOLE |Built | — | Shared player/client tests and both actual-CDN suites pass canonical-prefix playback, the original seven and expanded 15 compiled checkpoints, golden regression, approval eligibility, stale navigation, rewind and restart. |
| initial-position | F | WHEN EXEC opens a story, it SHALL show CRM and any accepted customer context before the first checkpoint; the shared player SHALL also support Demo Console's configured initial checkpoint. | Both |Built |Built | Both production Focus and Journey begin with CRM/context and a paused before-first story; no-context openings are truthful. [EXEC adoption proof][exec-proof]. |
| advance-back-restart | F | WHEN Advance, Back or Restart is activated, the player SHALL respectively select the next checkpoint, previous checkpoint or configured initial position without changing recording bytes. | CONSOLE |Built | — | Shared player/client tests and both actual-CDN suites pass canonical-prefix playback, the original seven and expanded 15 compiled checkpoints, golden regression, approval eligibility, stale navigation, rewind and restart. |
| navigation-races | F | IF navigation repeats rapidly or a callback belongs to a previous recording or position, THEN the player SHALL clamp valid navigation and ignore obsolete callbacks. | CONSOLE |Built | — | Shared player/client tests and both actual-CDN suites pass canonical-prefix playback, the original seven and expanded 15 compiled checkpoints, golden regression, approval eligibility, stale navigation, rewind and restart. |
| renderer-position-parity | F | WHEN the operator changes between React and Google UI modules, the player SHALL preserve the recording, cursor, context and displayed facts at that cursor. | Both |Built |Built | The identical imported player retains the prefix on renderer changes; detached browser proof switches the actual EXEC first checkpoint from React to Google. Shared switching/seek regressions pass. [EXEC adoption proof][exec-proof]. |
| recorded-approval | F | WHEN an eligible recorded approval is activated, the player SHALL consume only the next window that transitions the same execution from pending through RUNNING to COMPLETED. | CONSOLE |Built | — | Shared player/client tests and both actual-CDN suites pass canonical-prefix playback, the original seven and expanded 15 compiled checkpoints, golden regression, approval eligibility, stale navigation, rewind and restart. |
| unsupported-approval | F | IF the current execution lacks that next recorded transition, THEN approval SHALL remain disabled; stale or mismatched execution requests SHALL be ignored and unsupported rejection SHALL remain disabled. | CONSOLE |Built | — | Shared player/client tests and both actual-CDN suites pass canonical-prefix playback, the original seven and expanded 15 compiled checkpoints, golden regression, approval eligibility, stale navigation, rewind and restart. |
| explicit-recorded-speech | F | WHEN a beat contains guidance or a suggested reply, the compiler and player SHALL create agent transcript speech only when the author supplied explicit spoken agent text. | CONSOLE |Built | — | Compiler tests preserve explicit speech and recorded summary independently. Both compiled renderers expose the authored transcript and summary without inference or provider traffic. |
| recorded-summary | F | WHEN the recording supplies a summary, the player SHALL expose that recorded summary, including before wrap-up, without generating a new one or substituting the customer opening. | Both |Built |Built | Both actual EXEC renderers display the authored terminal summary. End generates no text and cannot reveal unseen events. [EXEC adoption proof][exec-proof]. |
| end-and-restart | F | WHEN End and summarize is activated after a recorded summary is available, EXEC SHALL show that summary and end its local journey without consuming unseen events; a later Restart SHALL reset playback without reopening the ended journey. | EXEC | Deferred |Built | Host tests and all four production journeys prove summary-gated End, expected journey ID, retained ended state on Restart and immutable recording bytes. In-flight End blocks story switching. [EXEC adoption proof][exec-proof]. |

## Cockpit and Google UI modules

2026-09-17: the in-page replay frame and its fabricated event bus are removed;
the Live-module surface now mounts the real `<agent-assist-companion-agent>`
connector through `mountUim` against the replay-local runtime
(`companion_replay/uim_runtime`). Rows below written against the frame adapter
bind the real-connector path where the same behavior exists — "frame" reads as
"mounted module". The surface's own rows (composition, cursor, permutations)
live in the [consumer contract](consumer-contract.md).

| Handle | Type | EARS requirement | Owner | Console state | EXEC state | Evidence and acceptance remaining |
|---|---|---|---|---|---|---|
| pure-cockpit-slots | F | The shared cockpit SHALL accept explicit state and slots for CRM, customer context, chrome, controls, transcript composition and assist content without importing live clients or fetching provider state. | CONSOLE |Built | — | Explicit CRM/context/control/state slots and the audited host projection pass unit tests, import closure checks and isolated Replay build. Actual EXEC composition is deferred. |
| shared-exec-host | F | WHEN EXEC opens Journey or Focus, both routes SHALL use the same cockpit feature and shared player with pack-owned branding and CRM content. | EXEC | Deferred |Built | Actual Focus, Journey and Insights navigation use one ReplayCockpitHost and shared player; the same two compiled artifacts and pack-owned CRM/branding are served. [EXEC adoption proof][exec-proof]. |
| checkpoint-focus | F | WHEN navigation changes the checkpoint target, the cockpit SHALL select the relevant React tab and focus or highlight the visible retained entity or supported module region. | CONSOLE |Built | — | Both actual-CDN suites pass retained guidance/tool targets, manual tabs and seek restoration; compiler tests resolve replaced semantic guidance to the retained delivery. Coverage is limited to admitted shapes. |
| manual-inspection | F | WHEN an operator inspects another tab or expands a panel, the cockpit SHALL preserve the recording position and return target selection to the next navigated checkpoint. | Both |Built |Built | Imported player pause/inspection/seek semantics pass the shared actual-CDN regression suite; EXEC consumes identical source and passes both renderers. [EXEC adoption proof][exec-proof]. |
| read-only-interaction | F | WHILE Replay is active, all caller, agent and reactive composers, microphones, editing, feedback submission and smart-reply sending SHALL be disabled; recorded approval remains the only enabled tool action. | Both |Built |Built | EXEC uses the shared read-only player and actual Google frame, without a live client, unscripted composer or agent-side audio path. Actual approval choreography is local. [EXEC adoption proof][exec-proof]. |
| actual-google-renderer | F | WHERE Google UI modules are selected, the host SHALL render Google's actual component through the canonical adapter without constructing the live UI Modules Connector or substituting a React imitation. | CONSOLE |Built | — | Frame boundary tests and actual-CDN acceptance pass read-only behavior, actual components, disposable prefix frames and origin/source/generation/execution validation. Ambiguous Google tool names fail closed with React recovery. |
| module-ready-state | F | WHEN a module frame starts, the host SHALL wait for its observed subscriptions and rendered readiness before declaring it ready, with a bounded timeout and visible retry on failure. | CONSOLE |Built | — | Compiled-service browser acceptance passes malformed artifact and actual-CDN failure/retry; React remains available at the same cursor. Loader and frame unit tests cover bounded waits and stale recovery. |
| module-prefix-reset | F | WHEN playback seeks or restarts, the module host SHALL discard prior module state and render only the selected prefix without future cards, duplicate history or retained delivery memos. | CONSOLE |Built | — | Frame boundary tests and actual-CDN acceptance pass read-only behavior, actual components, disposable prefix frames and origin/source/generation/execution validation. Ambiguous Google tool names fail closed with React recovery. |
| module-isolation | NF | WHILE a module frame is mounted, its scripts, styles, event subscriptions and global state SHALL remain isolated from the host and obsolete frames SHALL be disposed. | CONSOLE |Built | — | Frame boundary tests and actual-CDN acceptance pass read-only behavior, actual components, disposable prefix frames and origin/source/generation/execution validation. Ambiguous Google tool names fail closed with React recovery. |
| module-command-validation | NF | IF a frame action has an unexpected origin, source window, generation or execution identity, THEN the host SHALL reject it without moving playback or issuing a live command. | CONSOLE |Built | — | Frame boundary tests and actual-CDN acceptance pass read-only behavior, actual components, disposable prefix frames and origin/source/generation/execution validation. Ambiguous Google tool names fail closed with React recovery. |
| guidance-and-tools | F | WHEN a checkpoint targets guidance, the Google view SHALL show that retained guidance with its current attached tool states, even when newer or older cards also exist. | CONSOLE |Built | — | Both actual-CDN suites pass retained guidance/tool targets, manual tabs and seek restoration; compiler tests resolve replaced semantic guidance to the retained delivery. Coverage is limited to admitted shapes. |
| workflow-placement | F | WHEN a checkpoint targets a workflow, the Google view SHALL show the native module workflow; other targets SHALL use the module's native guidance or reactive view. | CONSOLE |Built | — | Native renderer owns placement; no duplicate host workflow strip. |
| module-supplements | F | WHERE Google UI modules are selected, the assistance region SHALL contain only native module content plus host loading/error/retry UI. Custom React supplements SHALL NOT be rendered. | CONSOLE |Built | — | Canonical recording content remains intact; fields without a native surface remain available in Custom UI. Supersedes the earlier host-supplement exception. |
| reactive-operation-pairing | F | WHEN recorded reactive answers render, the adapter SHALL associate them with the matching question and operation identity and preserve supported grounding references. | CONSOLE |Built | — | Deterministic inquiry/operation/answer identities and optional grounding pass compiler/client checks and actual Google answer/source pairing in the 15-beat coverage pack. |
| module-failure-recovery | F | IF Google assets fail or time out, THEN the host SHALL show module failure and keep React playback available at the same cursor; a later successful load SHALL clear the stale failure. | CONSOLE |Built | — | Compiled-service browser acceptance passes malformed artifact and actual-CDN failure/retry; React remains available at the same cursor. Loader and frame unit tests cover bounded waits and stale recovery. |
| insights-and-reset | F | WHEN EXEC navigates to Insights or resets the whole journey, it SHALL preserve the existing Insights route and clear replay state only according to the journey lifecycle. | EXEC | Deferred |Built | All four production journeys reach Insights, return to Agent Assist, reset the expected journey and clear context. Host tests cover failed reset readback and obsolete callbacks. [EXEC adoption proof][exec-proof]. |

## Authoring and capability coverage

| Handle | Type | EARS requirement | Owner | Console state | EXEC state | Evidence and acceptance remaining |
|---|---|---|---|---|---|---|
| authoring-source | F | WHEN implementing a reviewed presenter script derived from customer and standing requirements, the build SHALL express its playback in typed `frames.json` version 2; canonical recording output SHALL be generated rather than separately authored. | CONSOLE |Built | — | The customer workflow uses one `02-spec/presenter.md`; the neutral scaffold and worked examples compile without a second narrative. Service tests verify identical recording bytes and HTTP delivery without prose. Human script and requirement coverage remain rehearsal checks. [Author guide][author-guide]; [service tests](../../middleware/replay/tests/test_service.py). |
| strict-authoring | F | WHEN typed frames are loaded, the compiler SHALL reject unknown nested fields, coercions, invalid bounds and unsupported shapes, require 1–100 beats, and resolve one valid primary highlight per beat. | CONSOLE |Built | — | Service/compiler and client validation suites pass malformed envelope, unsupported shape, bounds, identity, checkpoint coverage and invalid final-beat rejection. Unreviewed imports fail before readiness. |
| prose-and-references | F | WHEN authoring inputs are checked, structural checks SHALL verify declared source use without grading narrative claims; WHEN a legacy pack declares a narrative, its beat headings SHALL match the frame titles. | CONSOLE |Built | — | Tests cover source validation without prose and rejection of mismatched declared headings; existing pack compatibility remains covered. Presenter-to-build correspondence is reviewed during rehearsal. [Author guide][author-guide]; [service tests](../../middleware/replay/tests/test_service.py); [authoring tests](../../middleware/replay/tests/test_authoring.py). |
| evidence-admission | F | WHEN a shape is admitted, the catalog SHALL identify its exact source commit and SHA-256, selected recording sequences or source-confirmed contract sections, provider/gateway/Kit/module origin, allowed substitutions, fixed fields and safe tool projections. | CONSOLE |Built | — | Six capture-derived shapes remain unchanged; nine contract admissions use six exact pinned source snapshots with per-shape origins, required evidence classes and selectors. Changed/unreviewed capture bytes still fail. Independent pin/hash/selector review and 120 Replay tests pass. |
| no-invented-capabilities | F | IF a requested capability lacks observed evidence, THEN compilation SHALL fail before readiness and identify the missing shape rather than deriving provider behavior from a type, fabricating fields or omitting the capability. | CONSOLE |Built | — | Service/compiler and client validation suites pass malformed envelope, unsupported shape, bounds, identity, checkpoint coverage and invalid final-beat rejection. Unreviewed imports fail before readiness. |
| baseline-shapes | F | The compiler SHALL support admitted transcript, guidance, initial workflow, read-only tool, recorded confirmation and summary shapes with their observed lifecycle and projection limits. | CONSOLE |Built | — | The six unchanged admitted shapes compile into the neutral 13-event/7-checkpoint artifact and pass both actual renderers. Source inventory pins 32 evidence sources; no synthetic capability admission. |
| guidance-details | F | WHERE a migrated story uses guidance bullets, questions or citations, the compiler and both renderers SHALL preserve populated content and valid source references. | CONSOLE |Built | — | Typed questions, instructions and bounded article/citation projections pass both renderers. Google mode uses labeled host details where the NBA template omits fields. Populated content and sources pass both-size browser acceptance. |
| workflow-and-variables | F | WHERE a migrated story uses workflow progression or collected variables, Replay SHALL preserve recorded step transitions, current state and variable values through advance and rewind. | CONSOLE |Built | — | Sequential transitions, required typed values, stable identities and blackboard pass compiler/client tests and all 15 checkpoints forward/back/restart. Actual Google workflow and read-only host values retain completed and earlier states. |
| replies-sentiment-notices | F | WHERE a migrated story uses smart replies and clearing, sentiment or status/degradation notices, Replay SHALL preserve their recorded appearance, updates and removal at each prefix. | CONSOLE |Built | — | Canonical empty reply batches clear while omission retains; sentiment and typed notices preserve prefix state; blackboard values remain internal recording state. Both-size browser coverage and reducer/compiler tests pass; module omissions have labeled host surfaces. |
| reactive-content | F | WHERE a migrated story uses reactive questions, answers or grounding citations, Replay SHALL render the recorded exchange and provenance without allowing an unscripted query. | CONSOLE |Built | — | Grounded and ungrounded exchanges pass deterministic mapping, inquiry/answer pairing and source visibility checks through both renderers. Composers remain disabled and navigation makes no provider request. |
| tool-outcome-truth | F | WHERE a story displays a tool result or confirmation outcome, Replay SHALL use only an admitted safe projection and SHALL distinguish a recorded preview from a real completed business write. | CONSOLE |Built | — | Masked readonly reactive tools, bounded failed-tool display with disabled Rerun, and guidance-bound recorded confirmation pass actual-component acceptance. Initial reactive confirmed-tool attachments fail before readiness because their completion lifecycle is unsupported; authored outcomes never claim real writes. |
| repeated-guidance-target | F | WHEN repeated semantic guidance replaces a retained card, the compiled checkpoint SHALL target the actual retained delivery and preserve exact checkpoint coverage. | CONSOLE |Built | — | Both actual-CDN suites pass retained guidance/tool targets, manual tabs and seek restoration; compiler tests resolve replaced semantic guidance to the retained delivery. Coverage is limited to admitted shapes. |
| pack-migration | F | WHEN `google-reference` and `cymbal-air` migrate, their stories SHALL retain every approved visible capability and claim under version 2; absent packs SHALL not be invented to satisfy coverage. | EXEC | Deferred | Built | Both actual compiled stories pass React and Google with preserved original speech, tools, workflow, risk, confidence and citations. Bobby must review the added authored summaries and corrected waiver reply pacing. [EXEC adoption proof][exec-proof]. |
| authoring-library | F | Companion Replay SHALL provide reusable frame examples, capability limits and build instructions that allow a new brand story to be authored entirely in its pack. | CONSOLE |Built | — | Upstream typed v2 compiler, CLI --check-story, author instructions and neutral pack are complete; structural prose/reference checks pass. Human narrative acceptance is tracked under requirements-closeout. [Author guide][author-guide]; |

## Replay presentation mode

This extension presents a staged conversation and operator activity with compact
playback controls. The existing click-through mode remains available for
presenter-led inspection. Bobby approved implementation against these rows.
They now belong to the Console finish; earlier technical proof covers only the
previous click-through implementation.

Each demo owns a UUID generated once during authoring and carried into its
build. A dropdown in Replay options switches among the demos included
in that build. Names make them easy to select; UUIDs identify them consistently
across a presentation session and later builds. This extends the current
single-pack service. Build and verification state is tracked in the rows below.

Example sequence: a caller message arrives in the transcript; guidance appears;
the human agent’s authored reply fills their customer-conversation composer;
a local Send animation commits that reply to the transcript; an interaction
opens a source or approves an eligible recorded tool; the admitted recorded
outcome appears. The human agent’s reply composer is distinct from the reactive
Companion question composer.

Cockpit interactions are scripted directly in the pack as a short sequence of
button actions and scroll destinations with timing. The assistant authors the
sequence; Bobby can walk through the story to refine targets and pacing. Click
recording, interaction capture and a recorder/editor UI are excluded. The
sequence references canonical event identities and stable cockpit targets.
The manifest references a separate `playback.json`; canonical version 2
frames retain their provider and transcript meaning. The [author guide][author-guide]
and service schema own the action and timing contract.

| Handle | Type | EARS requirement | Owner | Console state | EXEC state | Evidence and acceptance remaining |
|---|---|---|---|---|---|---|
| replay-presentation-choice | F | WHEN replay presentation mode is selected, the host SHALL follow the shared cockpit presentation requirements and expose Back, Play/Pause, Next and Restart. | Both | Built | Deferred | Console playback now sits in the call-controls panel. Prior linked proof covers playback behavior; EXEC adoption of the updated layout remains separate. |
| replay-session-identity | F | WHEN a replay is authored, its pack SHALL receive one generated UUID that is saved with the demo and included unchanged in build metadata; the host SHALL make its abbreviated and full UUID accessible and copyable in Replay options. | Both |Built |Built | Both pack manifests retain saved UUIDs across builds, service delivery, Restart and detached installation. The imported accessible UUID/copy control is unchanged. [EXEC adoption proof][exec-proof]. |
| replay-demo-library | F | WHEN a build includes multiple replays, the service SHALL validate and compile the configured set before readiness and expose an immutable catalog containing each demo’s UUID, display name and artifact binding, with one configured default. | CONSOLE |Built | — | Two included packs compile before readiness, with confined paths, unique identities, immutable UUID routes and default aliases. Isolated wheel and full Console composition pass. |
| replay-demo-selector | F | WHEN multiple demos are available, Replay options SHALL offer a dropdown listing their display names and abbreviated UUIDs; selecting one SHALL pause playback, cancel pending actions and drafts, and load that demo’s opening in a paused state while retaining the chosen renderer. | Both |Built |Built | EXEC host regression proves a two-story library switches to a paused opening without resetting the real receipt. Shared actual-browser A→B→A and renderer-retention tests pass. Each supplied brand currently contains one story. [EXEC adoption proof][exec-proof]. |
| replay-incoming-turn | F | WHEN a scheduled caller event is reached, the player SHALL insert the authored customer turn as an incoming message without displaying a customer composer or requiring the presenter to type it. | CONSOLE |Built | — | Both authored demos pass incoming transcript text and role ordering; compiler and pure-prefix tests cover exactly-once event commitment. |
| replay-agent-draft-send | F | WHEN a scheduled human-agent reply is reached, the player SHALL display its authored text in the agent’s customer-conversation composer, visibly stage the local Send action, commit the corresponding canonical transcript event exactly once and clear the draft. | CONSOLE |Built | — | Both renderers pass paused draft, visible Send, single canonical commit, renderer change during draft and clear-on-switch. Short cue and focus-preservation regressions pass. |
| replay-assistance-timing | F | WHEN a scheduled assistance event is reached, the player SHALL reveal its admitted guidance, replies, workflow, reactive answer, tool state or summary at the authored point in the conversation while preserving canonical ordering. | CONSOLE |Built | — | Seven- and fifteen-beat presentations preserve canonical cue order and render current assistance. Browser checks cover workflow, sources, approval and visible final summary. |
| replay-interaction-authoring | F | WHEN an author defines or edits cockpit actions, the story SHALL retain an ordered, portable presentation track naming each action’s stable identity, target, timing and expected local result, bound to the selected recording identity. | CONSOLE |Built | — | Pack-owned `playback.json` compiles typed actions into identity-bound cues. Invalid timing/targets/approval windows and collapsed composer phases fail validation. Full author recipe and two examples are published. |
| replay-interaction-playback | F | WHEN a scripted cockpit action is due, the player SHALL visibly indicate its target and reproduce its supported local UI effect, including an eligible recorded approval, without invoking live message, model or tool commands. | CONSOLE |Built | — | Actual controls pass guidance/source/workflow inspection, tabs, scroll and recorded approval. Google Run acknowledges its existing CONFIRM event; no second dialog is invented and no live command is issued. |
| replay-renderer-targets | F | WHEN an interaction track runs in either renderer, the host SHALL resolve each semantic target to the supported React, actual Google module or explicitly labeled host surface and SHALL identify any unsupported target before playback. | CONSOLE |Built | — | Typed semantic targets map to React, actual Google controls and labeled host details. Browser action markers and resulting visible content pass; disabled future workflow steps remain disabled. |
| replay-transcript-follow | NF | WHEN a recorded human message is revealed, the presentation player SHALL keep the newest message visible unless an explicit authored scroll position selects otherwise; WHILE paused, ordinary rerenders SHALL preserve manual transcript inspection. | Both |Built |Built | Focused regression fails before the fix and passes afterward. Actual nine-beat React/Google tests keep the sent promise and final customer message fully visible with transcript bottom gap 0; EXEC production checks also require a bottom gap ≤2px. [EXEC adoption proof][exec-proof]. |
| replay-clock-and-interruption | NF | WHILE replay is playing, a local playback clock SHALL govern delays, drafts and interactions; WHEN paused, backgrounded or interrupted by manual inspection, pending effects SHALL stop until an explicit resume or seek. | CONSOLE |Built | — | Local cue-bound clock passes pause/background, short timing, manual pointer/keyboard inspection and explicit resume tests; no delayed catch-up or duplicate commit. |
| replay-seek-restoration | NF | WHEN the operator seeks, restarts, changes renderer or loads another story, the player SHALL cancel obsolete callbacks and reconstruct the canonical prefix, draft and cockpit presentation state at that position without re-executing earlier commands. | CONSOLE |Built | — | Pure position folds and canceled generations restore draft, prefix, tabs, expansions and scrolling. Browser rewind/restart, mid-draft renderer switching and demo isolation pass. |
| replay-presentation-accessibility | NF | WHERE reduced motion is requested, the player SHALL preserve content and event order with immediate draft display and nonanimated action cues, while keeping playback controls keyboard operable and announcements tied to meaningful state changes. | Both |Built |Built | The identical shared controls pass reduced-motion/keyboard regressions; EXEC confirms focusable navigation and bounded layouts at 1280×800 and 1440×900. [EXEC adoption proof][exec-proof]. |
| replay-presentation-acceptance | NF | Before replay presentation is accepted, a new pack SHALL be authored from the documented workflow and its incoming turns, draft/send phases and directly scripted interactions SHALL pass deterministic playback in both actual renderers with zero live provider traffic. | Both | Built | Built | New v2 stories and scripted actions pass both actual renderers with no provider traffic; Bobby’s content, pacing and visual walkthrough remains. [EXEC adoption proof][exec-proof]. |

Existing admission, masked tool projections and no-live-fallback requirements
continue to apply. This extension needs presentation state and host interaction
support; it does not require new provider capabilities for the currently
supported story surfaces. An unsupported reactive confirmed-tool lifecycle is
still unsupported until its own reconciliation is implemented and verified.

## EXEC adoption prerequisites

The actual EXEC pack audit found gaps beyond the two verified standalone demos.
The [adoption spec](../../../gecx-executive-demo/.adlc/spec/companion-replay.md)
and [readiness assessment](../../../gecx-executive-demo/.adlc/assessment/companion-replay-readiness.md)
identify them. These upstream rows must pass before EXEC replacement is enabled.
They add Replay capability; they do not add live Kit/provider requirements.

| Handle | Type | EARS requirement | Owner | Console state | EXEC state | Evidence and acceptance remaining |
|---|---|---|---|---|---|---|
| presentation-host-control | F | WHEN a host owns journey lifecycle, Replay SHALL expose one controlled timed-player view over the same playback clock and canonical prefix so the host can pause, inspect available summary and reset playback without executing future events. | CONSOLE |Built | — | Final committed archive, full CI, actual Google/React pack and scripted approval tests, transcript-follow checks and fresh archive installs pass. Human story review remains separate. |
| authored-tool-projections | F | WHERE an admitted authored story declares safe display parameters, bounded text results, underscore action names or risk, Replay SHALL preserve those values using explicitly authored patterns while keeping captured-pattern masks, limits and exact-recording restrictions unchanged. | CONSOLE |Built | — | Final committed archive, full CI, actual Google/React pack and scripted approval tests, transcript-follow checks and fresh archive installs pass. Human story review remains separate. |
| workflow-opening-state | F | WHEN an authored story begins with its first workflow step already complete, Replay SHALL validate required collected values and preserve the resulting contiguous opening state without inserting a fake visible verification step. | CONSOLE |Built | — | Final committed archive, full CI, four actual-pack browser cases, three original presentation regressions and exact nine-beat EXEC choreography pass. Human story review remains separate. |
| visible-risk-and-confidence | F | WHERE a replay contains gate risk or smart-reply confidence, both renderers SHALL show the authored values without inventing absent values; Google omissions SHALL use labeled host content. | CONSOLE |Built | — | Final committed archive, full CI, four actual-pack browser cases, three original presentation regressions and exact nine-beat EXEC choreography pass. Human story review remains separate. |
| exec-pack-compatibility | NF | Before EXEC replaces its player, both existing EXEC stories SHALL compile and pass both shared renderers with their approved speech, tool outcomes, workflow, risk, confidence and citations preserved. | CONSOLE |Built | — | Final committed archive, full CI, four actual-pack browser cases, three original presentation regressions and exact nine-beat EXEC choreography pass. Human story review remains separate. |

## Real customer context and the scripted opening

These rows belong to EXEC's journey integration. Companion Replay accepts the
opening through a host slot; it does not need CES or Dialogflow to play a story.
Demo Console can replay without a preceding customer conversation.

| Handle | Type | EARS requirement | Owner | Console state | EXEC state | Evidence and acceptance remaining |
|---|---|---|---|---|---|---|
| customer-api-selection | F | WHEN a pack selects CES `bidi-run-session` or Dialogflow `dialogflow-bidi`, EXEC SHALL start only that customer transport and feed its normalized transcript to the same local opening flow without API fallback. | EXEC | Deferred | Built | CES and Dialogflow selected-only binding tests pass; both shipped packs currently select Dialogflow bidi. Four real transport/modality rehearsals remain. [EXEC adoption proof][exec-proof]. |
| customer-api-binding | F | WHERE direct CES is selected, a Dialogflow profile SHALL not be required; WHERE Dialogflow is selected, its resolved profile SHALL be validated before startup without enabling live Agent Assist. | EXEC | Deferred |Built | Selected CES without a Dialogflow profile succeeds; selected Dialogflow without its binding fails before startup. No agent-side runtime inference remains. [EXEC adoption proof][exec-proof]. |
| committed-speaker-capture | F | WHEN a normalized caller or virtual-agent text message commits, EXEC SHALL capture its original speaker, text and stable message identity once in normalized order, excluding partial, failed, empty and nontext content. | EXEC | Deferred | Built | Existing capture/bridge tests and consumer API regression pass unchanged speaker/message identities. Actual text and voice finals from both customer providers remain unverified. [EXEC adoption proof][exec-proof]. |
| ordered-acknowledgement | F | WHEN captured messages are persisted, EXEC SHALL wait for ordered acknowledgements; an identical message retry SHALL return its original sequence and conflicting content for the same identity SHALL fail. | EXEC | Deferred | Built | Ordered capture, idempotent sequence and conflict tests pass in both working and detached CI. Rehearse the final real write at handoff. [EXEC adoption proof][exec-proof]. |
| settle-before-opening | F | WHEN the operator starts the Agent Assist story, EXEC SHALL disable input, settle the active normalized turn, flush acknowledged transcript writes and keep the widget mounted until capture succeeds. | EXEC | Deferred | Built | App/bridge tests pass delayed final settlement, persistence and retry. Real voice final delivery remains unverified; local stop is not transport-close acknowledgement. [EXEC adoption proof][exec-proof]. |
| capture-timeout | F | IF normalized settlement exceeds 10 seconds or persistence fails, THEN EXEC SHALL show a retryable transition error, preserve accepted transcript and permit reset without presenting partial capture as complete. | EXEC | Deferred | Built | Bridge/App timeout and retry regressions pass; final real transport rehearsal remains required. [EXEC adoption proof][exec-proof]. |
| immutable-receipt | F | WHEN handoff is requested with the expected accepted sequence, EXEC SHALL freeze that exact transcript and opening into a deeply immutable receipt and return the same receipt for the same idempotent request. | EXEC | Deferred | Built | Deep immutable receipt/idempotency API tests and four synthetic browser journeys pass. Actual captured exchange comparison remains under customer-capture-acceptance. [EXEC adoption proof][exec-proof]. |
| stale-journey-rejection | F | IF a write, handoff or end request belongs to an obsolete journey, conflicts with an accepted boundary or arrives after closure, THEN EXEC SHALL reject it without modifying a receipt or a newer journey. | EXEC | Deferred |Built | Current-journey identity is required for End/Reset; API regressions reject missing/stale IDs, and browser/host tests prevent obsolete context restoration. [EXEC adoption proof][exec-proof]. |
| extractive-opening | F | WHEN a receipt is created, EXEC SHALL derive its opening from the first committed caller request and latest completed virtual-agent reply, label it extractive, and limit each excerpt to 280 characters with visible truncation. | EXEC | Deferred | Built | First-caller/latest-assistant bounded extract tests pass and both renderers show the extractive label; final human review of the opening remains. [EXEC adoption proof][exec-proof]. |
| missing-context-truth | F | IF either speaker or actual inferred intent is unavailable, THEN the opening SHALL identify the missing context without fabricating speech, inserting pack transfer copy or presenting pack intent as live inference. | EXEC | Deferred |Built | Both actual production entrypoints display the explicit missing-context state after reset/reload; receipt tests cover missing speakers and configured metadata labels. [EXEC adoption proof][exec-proof]. |
| separate-context-slot | F | WHEN Replay starts with a receipt, the cockpit SHALL display the extract and expandable both-speaker transcript separately from the scripted story and its wrap-up summary. | EXEC | Deferred |Built | All four actual EXEC journeys show the synthetic local extract and expandable both-speaker receipt separately from scripted transcript and summary. Real transport proof remains in customer-capture-acceptance. [EXEC adoption proof][exec-proof]. |
| context-navigation-lifetime | F | WHEN the operator goes Back, restarts or remounts the same journey, its opening SHALL remain unchanged; WHEN the whole journey resets, it SHALL clear immediately even if subsequent state readback fails. | EXEC | Deferred |Built | Host tests and browser journeys preserve context through Restart and remount and clear it immediately on reset, including failed readback and stale response cases. [EXEC adoption proof][exec-proof]. |
| context-recording-independence | NF | WHILE real customer context changes, the canonical recording's bytes, event identities, checkpoint numbering and scripted summary SHALL remain unchanged. | Both |Built | Built | Synthetic customer receipts remain separate and recordings byte-identical across navigation, reset and detached compilation. Four real transport rehearsals remain. [EXEC adoption proof][exec-proof]. |
| customer-capture-acceptance | NF | Before customer-context requirements are complete, EXEC SHALL pass text and voice rehearsals through both CES and Dialogflow, comparing the expanded receipt to the actual exchange including the final assistant reply immediately before handoff. | EXEC | Deferred | Blocked | Four real CES/Dialogflow × text/voice cases remain. Synthetic receipts and hermetic tests do not replace them; no provider resource writes or new live operations were performed. [EXEC adoption proof][exec-proof]. |

## Packaging, cleanup and nonfunctional acceptance

| Handle | Type | EARS requirement | Owner | Console state | EXEC state | Evidence and acceptance remaining |
|---|---|---|---|---|---|---|
| narrow-distribution | NF | Companion Replay SHALL distribute only its service, canonical DTOs, pure replay/UIM imports and required presentation closure, with full live runtime exports and dependencies absent from the replay profile. | CONSOLE |Built | — | Standalone service, exact Kit DTO projection and 69-file host profile pass vendor checks and isolated wheel startup with no full gateway or Google installation. |
| one-source-pin | NF | WHEN EXEC vendors Replay, all client, Python, library and host files SHALL come from one actual upstream Git archive revision with recorded provenance and upstream-owned copy rules. | Both |Built |Built | Client/service/models/library/hosts are synchronized from one committed archive in aa-companion.toml with zero drift. The final pin changes only upstream test history; imported runtime files match the detached tested candidate exactly. [EXEC adoption proof][exec-proof]. |
| no-import-fallback | NF | IF canonical dependencies are missing or inconsistent, THEN the Replay service SHALL fail explicitly without importing an installed full Kit or a sibling checkout as a production fallback. | Both |Built |Built | A committed archive with no sibling Console checkout passes locked installation, complete CI, compilation and actual HTTP/browser rendering. [EXEC adoption proof][exec-proof]. |
| detached-consumer | NF | WHEN a fresh EXEC clone builds from its committed files and locked dependencies, it SHALL compile and play its selected pack without a sibling repository or access to the upstream Git remote. | EXEC | Deferred |Built | Committed EXEC candidate be5b2ca passed fresh npm/uv locked installation, full CI, production build, both-pack HTTP smoke and React→actual-Google prefix rendering in a temporary directory with no sibling checkout or upstream remote use. [EXEC adoption proof][exec-proof]. |
| workspace-and-container | NF | WHEN Replay is integrated, workspace manifests, lockfiles, scoped aliases, iframe build entry and Docker copies SHALL resolve the same supported dependency closure in local and container builds. | EXEC | Deferred | Blocked | All workspace locks, scoped aliases, module entry and Docker COPY inputs pass inspection plus working/detached builds. A unified-container build/boot remains blocked because no local container engine is available. [EXEC adoption proof][exec-proof]. |
| no-replay-provider-traffic | NF | WHILE either application plays or approves a recording, it SHALL make zero live AA/model/tool/SSE/WebSocket/audio requests and SHALL require no provider credentials for Replay. | Both |Built |Built | Four complete production journeys and two detached render probes contain no live customer/provider/tool/Kit/audio requests; Google mode uses the actual CDN. [EXEC adoption proof][exec-proof]. |
| browser-safe-data | NF | Recording artifacts, browser events and replay errors SHALL exclude credentials, full provider resource names and raw tool arguments/results, using only approved masked projections. | Both |Built |Built | Canonical safe projections remain unchanged; EXEC keeps provider resource bindings server-only and separates real receipt data from immutable authored artifacts. Shared validation and consumer API tests pass. [EXEC adoption proof][exec-proof]. |
| deterministic-output | NF | For identical authored inputs and pinned dependencies, compilation SHALL produce byte-identical events, IDs and timestamps with explicit synthetic provenance, and cursor movement SHALL require no server round trip. | Both |Built |Built | Both pack artifacts retain exact immutable hashes through playback, End/Restart and separate detached compilation. Timed/approval controls stay local. [EXEC adoption proof][exec-proof]. |
| accessible-controls | NF | WHILE Replay is displayed, renderer selection and navigation SHALL be keyboard operable, expose accessible labels and disabled states, and announce meaningful status without unexpected focus theft. | Both |Built |Built | Shared keyboard/status tests and actual EXEC focusable controls pass. End/Back disabled states, readable labels and compact options remain exposed. [EXEC adoption proof][exec-proof]. |
| desktop-layout | NF | At 1440×900 and 1280×800, both renderers SHALL keep navigation visible, use existing design tokens, preserve resizable cockpit regions and avoid competing scroll containers for the module region. | Both | Built | Built | Actual EXEC screenshots and bounded dimensions pass at 1440×900 and 1280×800; 138 palette cases pass. Bobby’s final visual acceptance remains. [EXEC adoption proof][exec-proof]. |
| bounded-local-work | NF | The service SHALL compile once per artifact identity, the player SHALL calculate navigation locally, and React-only playback SHALL avoid loading Google module scripts. | Both |Built |Built | Readiness compiles the configured library, player navigation folds locally, and the React journey makes no Google module request. Shared loader and clock are consumed unchanged. [EXEC adoption proof][exec-proof]. |
| actionable-errors | NF | IF authoring, artifact, receipt or module processing fails, THEN diagnostics SHALL identify the affected pack, beat/field or lifecycle operation and a supported recovery without exposing sensitive payloads. | Both |Built |Built | EXEC host tests prove artifact and lifecycle retry messages, readiness rejects invalid libraries, and shared Google errors/retry remain unchanged; no fallback path exists. [EXEC adoption proof][exec-proof]. |
| cdn-change-proof | NF | WHEN Google module assets change, the release evidence SHALL record the asset hashes and rerun actual-component readiness, read-only controls, actions, rewind and failure acceptance before retaining module verification. | CONSOLE |Built | — | Current actual-CDN hashes, source/asset manifests, passing component suites and required revalidation procedure are recorded in |
| legacy-exec-removal | F | AFTER compiled stories pass both renderers in EXEC, EXEC SHALL remove its old server playback, stale Companion kit, duplicate assist DTOs, live-AA routes and per-visitor AA machinery while retaining customer gateway and local receipt lifecycle. | EXEC | Deferred |Built | Replacement gate passed all four actual brand/renderer journeys before old cockpit/player/Kit/provider/stream/audio/v1 files were removed. Retired APIs return 404; customer gateway and both deliberate base UI layers remain. [EXEC adoption proof][exec-proof]. |
| authoring-cleanup | F | AFTER version 2 migration passes, EXEC SHALL remove the obsolete frame parser and competing recording authoring path and update skills, examples, palette fixtures and author instructions to the supported flow. | EXEC | Deferred | Built | Retired v1 files/parser and competing authoring instructions are removed; skills, examples, palette and new-story/library recipe use pinned Replay. Bobby’s migrated-story review remains. [EXEC adoption proof][exec-proof]. |
| candidate-release-proof | NF | Before Replay is declared complete, both repositories SHALL pass required CI, final compiled-pack browser acceptance in both renderers, and applicable detached/container checks against the recorded candidate. | Both |Built | Built | Working and detached CI, final both-brand/both-renderer production playback and 138-case palette pass. Container boot and real transport/human acceptance remain. [EXEC adoption proof][exec-proof]. |
| requirements-closeout | NF | WHEN a change claims Replay complete, its review SHALL link every required row to current passing evidence and resolve all Partial, Built, Not built and Blocked rows without substituting new unit tests for outstanding human or live reviews. | Both | Built | Built | Technical implementation and evidence are reconciled here. Real customer transport, container boot and human content/UI rows remain open, so Replay requirements are not declared complete. [EXEC adoption proof][exec-proof]. |

## Dependencies outside the Replay completion ledger

| Dependency | Authoritative requirements | How Replay uses it |
|---|---|---|
| Canonical Kit and provider interfaces | [Frontend/client requirements](frontend-requirements.md), [event contract](../reference/event-contract.md), [provider contract](provider-contract.md) | Replay consumes supported canonical shapes and adapters; shared Kit behavior is verified under its own requirements. |
| Live runtime preservation | [Gateway runtime compatibility](gateway-requirements.md#live-runtime-compatibility) | A change to shared code must pass the applicable live regression gate. Live runtime completion is reported separately from Replay completion. |
| Active live-call lifecycle | [Host runtime mode lifecycle](frontend-requirements.md#runtime-mode-lifecycle) | The console host decides when an active live call permits a mode switch; Replay receives control only after that boundary. |

These dependencies do not add live inference, voice, tool execution or general
Kit delivery requirements to Replay. A shared-code release can be held by a
live regression without merging the two requirements ledgers.

## Evidence sources

The tests below are coverage anchors.
The EXEC build review remains historical consumer evidence. The source-owned
catalog defines admitted shapes; the rows above track current acceptance.

[core]: ../../middleware/client/src/replay/index.ts
[core-tests]: ../../middleware/client/tests/replay.test.ts
[validation-tests]: ../../middleware/client/tests/recording-schema.test.ts
[player-tests]: ../../frontend/src/hosts/guided/useGuidedDemo.test.tsx
[browser]: ../../frontend/acceptance/companion-replay.spec.ts
[module-tests]: ../../frontend/src/cockpit/assist/uim/UimReplayPanel.test.tsx
[cockpit]: ../../frontend/src/cockpit/CockpitView.tsx
[vendor-tests]: ../../repo-tooling/distribution/tests/test_vendor.py
[shapes]: ../../middleware/replay/recording-shapes/README.md
[exec-run]: ../../../gecx-executive-demo/.adlc/work/companion-replay/RUN.md
[build-review]: ../../../gecx-executive-demo/.adlc/work/companion-replay/BUILD-REVIEW.md
[compiler-tests]: ../../middleware/replay/tests/test_compiler.py
[capture-tests]: ../../../gecx-executive-demo/apps/portal/src/gecx-assistant-ui/transcriptCapture.test.ts
[bridge-tests]: ../../../gecx-executive-demo/apps/portal/src/gecx-assistant-ui/hostBridge.test.tsx
[receipt-tests]: ../../../gecx-executive-demo/apps/demo-api/tests/test_cxas_receipt.py
[receipt-api-tests]: ../../../gecx-executive-demo/apps/demo-api/tests/test_cxas_receipt_api.py
[app-tests]: ../../../gecx-executive-demo/apps/portal/src/App.handoff.test.tsx
[context]: ../../../gecx-executive-demo/features/cockpit/src/host/context/ConversationContext.tsx

Cross-repository links assume the two checkouts are siblings. Their repository
paths are `cloud-gtm/gecx-executive-demo` and
`cloud-gtm/agent-assist-demo-console`; the EXEC links refer to `click-thru-steps`.

[author-guide]: ../companion-replay.md

[exec-proof]: ../../../gecx-executive-demo/docs/evidence/companion-replay-adoption/README.md
