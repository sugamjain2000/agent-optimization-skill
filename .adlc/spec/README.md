# Agent Assist Demo Console specifications

The console includes standalone and paired Caller/Agent hosts, customer tenant
mode, a full live Companion runtime, and Companion Replay. These specifications
preserve design decisions, with active slice tickets in
[../tickets/](../tickets/). Master requirements live in
[deliverable/requirements.md](../deliverable/requirements.md); the
[source map](../../docs/README.md) locates current implementation and operating
guides.

## Wave 1 & Wave 2 workflow hardening, translation, and duplex voice (2026-11-09)

| Order | Specification | Tickets | Owns |
|---:|---|---|---|
| 1 | [Private GA `CompanionAgentWorkflows` delivery](companion-workflows-and-uim-delivery.md) | `AADC-001`, `AADC-005` | Protobuf-clean workflow wire emission, interactive cue stepper, `lint_demo_build.py`, streaming-first relay |
| 2 | [Replay through the notifier](replay-through-notifier.md) | `AADC-001` | Offline UIM workflow reducer, `stepVariables` persistence, local HITL confirmation, byte-identical recordings |
| 3 | [Customer tenant provisioning and hygiene](customer-tenant-provisioning-and-hygiene.md) | `AADC-002` | Same-project GCP guard, dual IAP/tenant deploy, `check_public_hygiene.py`, `check_model_hygiene.py` |
| 4 | [Real-time bidirectional translation and English wire relay](realtime-translation-turn-up.md) | `AADC-003` | Capability-gated `ES <-> EN` toggle, `gemini-3.8-flash` (`global`) wire relay, BiDi STT switching |
| 5 | [Solo-presenter duplex caller-turn TTS injection](duplex-caller-turn-tts.md) | `AADC-004` | `PresenterVoiceComposer` caller cues, `gemini-3.8-flash-tts` (`Charon`, `global`) cascade, 16 kHz BiDi injection |
| 6 | [Post-call Firestore call archive and Gemini QA judge](post-call-firestore-and-llm-judge.md) | `AADC-002` | `CompletedCallBundle` archive and `gemini-3.8-flash` (`global`) `CallEvaluation` judge |

## Customer tenant, Private GA workflows, and runtime hardening (2026-10-06)

Four specifications align `agent-assist-demo-console` with the `loso-builds`
work system, customer leave-behind / dedicated tenant machinery from `aa-demo`
("GECX Agent Assist Demo Guide v2"), and the October 6, 2026 Private GA
`CompanionAgentWorkflows`, `AUTOMATED_AGENT` warm handoff, and
`BidiStreamingAnalyzeContent` 95s rotation findings recorded in
[findings.md](../findings.md).

| Order | Specification | Scope rows | Owns |
|---:|---|---|---|
| 1 | [Work-system and test lane alignment](work-system-and-test-lanes.md) | 65, 66 | `.adlc/` reconciliation, diff-scoped `make check` lanes (`verify/*` -> `repo`, `gateway` `testpaths`), `verify/` script isolation, and removal of source-regex / `git show` tests from `tests/` |
| 2 | [Customer tenant identity gate, email attribution, Backplane roster, and public hygiene](customer-tenant-provisioning-and-hygiene.md) | 67, 68, 69, 70, 71, 79 | `AA_DEMO_TENANT` isolation guard, 3-tier RBAC (`caller` < `agent` < `admin`), non-Google-email 7-day HMAC invite links + bootstrap + IAP auth, session & `CompletedCallBundle` email attribution, Backplane `People & Invites` tab + `A1`–`A10` readiness + Agent-seat `Invite a Caller` link, and 3-layer public hygiene gate |
| 3 | [Private GA `CompanionAgentWorkflows` delivery](companion-workflows-and-uim-delivery.md) | 72, 73, 74 | UIM `xz() = tH() || Ll()` view-slot precedence and `suggestedWorkflows` title lookup in `uim/sanitize.py`, React `WorkflowCard` 5-step-type + `verbatim` badge support, and `:publish` `{"markLive": true}` + `END_OF_UTTERANCE` provisioning |
| 4 | [Warm handoff, audio/UIM hardening, and Cymbal seeds](warm-handoff-audio-hardening-and-cymbal-seeds.md) | 27, 75, 76, 77, 78 | Single-message `messages:batchCreate` (`1 message per call`) `AUTOMATED_AGENT` warm handoff + `ingestContextReferences`, 95s/110s Gemini ASR rotation + `0.25s` silence primers, cached `ParticipantsAsyncClient`, UIM `suggested-message-selected` bridge, and bundled Cymbal Bank/Mobile/Direct seeds |
| 5 | [Backplane journey presets, `JourneyReadinessMatrix` parity, and modality matrix verification](backplane-journey-presets-and-readiness-matrix.md) | 80, 81, 82 | Server-persisted Backplane modality presets (`/api/v1/backplane/runtime-profile`), shared `JourneyType` / `journey_needs.py` / `journey_readiness.py` parity with `gecx-demo-console`, and end-to-end Playwright modality matrix verification |

## Voice pilot port batch

Eleven specs cover the `v1` rows the voice pilot port audit produced. Work them
in this order; each is one slice you could demonstrate in one sitting.

Read the [build record](../work/voice-pilot-port-candidates/BUILD.md) and
[deliverable/requirements.md](../deliverable/requirements.md) before starting.

| Order | Spec | Scope rows | What it fixes |
|---:|---|---|---|
| 1 | [Agent-only tool data](agent-only-tool-data.md) | 01, 02, 03, 12, 13, 14, 15 | Tool data reaching the caller, tools running without approval, echoed reserved fields, silent session fallback |
| 2 | [Tool approval lifecycle](tool-approval-lifecycle.md) | 04, 05, 06, 07, 08, 11, 46, 58 | Approvals that can never succeed, reopened gates, blocked actions, failed-approval handling, decline through CANCEL |
| 3 | [Native tool card and questions](native-tool-card-and-questions.md) | 09, 10, 47 | Dropped edits, what Google's card shows, question timeouts |
| 4 | [Presenter turn delivery](presenter-turn-delivery.md) | 24, 25, 29, 30, 31, 33, 40 | Turns shown as delivered when they failed, lost drafts, lease loss, mic prompt, rejected ratings |
| 5 | [Call end and summary](call-end-and-summary.md) | 22, 23, 32, 51, 53 | End racing in-flight work, stuck summaries, summary after End, cleanup retries |
| 6 | [Voice media reliability](voice-media-reliability.md) | 21, 26, 35, 41, 42, 43 | Audio closed while connecting, paired playback rate, manual reconnect, overload closes, paired interim text |
| 7 | [Provider events and citations](provider-events-and-citations.md) | 16, 17, 18, 19, 20 | Missing article sources, rejected grounding, duplicates, reactive errors, endless push retries |
| 8 | [Remove custom shadow workflow state machine](remove-shadow-workflow-engine.md) | 58 (supersedes 34, 37, 48) | Removes custom shadow workflow engine (`uim/workflows.py`, `sops.py`, `sops.json`, `/workflows/*`) |
| 9 | [Console docs and operations records](console-docs-and-operations-records.md) | 38, 39, 49, 50 | Docs the pilot proved wrong, a dead drift check, Cloud Run settings, credentials note |
| 10 | [Cockpit layout polish](cockpit-layout-polish.md) | 36, 52, 54 | Thread spacing, controls panel height, serving revision |
| 11 | [Stricter frontend standards](stricter-frontend-standards.md) | 55, 56, 57 | Lint rules, TypeScript flags, shared form components |

- **Requirements:** [deliverable/requirements.md](../deliverable/requirements.md) is the master list.
- **Evidence:** the [port audit](../fix/voice-pilot-port-audit.md) and [findings.md](../findings.md) hold the findings behind every row.
- **Execution state:** the [build record](../work/voice-pilot-port-candidates/BUILD.md) holds authority, current state, and blockers.

## Modernization and operator backplane batch

| Specification | Scope rows | Owns |
|---|---|---|
| [Simplify React Companion Kit and Dialogflow normalizer](simplify-react-companion-kit.md) | 59, 60 | Single-pass React Kit reducer (`core/reducer.ts`), zero `uim/` imports in `core/`, and normalizer grounding `toolExecutions` + `citations` attachment |
| [Post-call Firestore call archive and Gemini QA judge](post-call-firestore-and-llm-judge.md) | 61, 62 | Consolidated `CompletedCallBundle` (`calls/{call_id}`) in memory/Firestore and async Vertex AI Gemini `CallEvaluation` judge |
| [Backplane operator view and customer splash unification](backplane-and-splash-unification.md) | 63, 64 | Customer-ready splash screen (`RoomPreview`), operator `BackplaneView` surface toggles (`seating`, `transport`, `composers`, `AssistView`), and Post-Call Firestore & Gemini QA Judge UI |
| [UIM connector transport](uim-connector-transport.md) | — | Direct `UiModulesConnector` REST proxy + `/ui-modules-socket` Socket.IO push bridge |

## Extraction design (2026-08-28)

Read the [source assessment](../roadmap/optum-leave-behind-extraction.md)
first. It pins source revisions, tests and gaps; it does not claim live proof.

| Specification | Owns |
|---|---|
| [Single-room customer leave-behind](single-room-customer-leave-behind.md) | Two-seat lobby, session/tab ownership, retained standalone mode, hosting/admission constraints |
| [Optum Companion/Dialogflow BFF extraction](optum-companion-bff-extraction.md) | Shared runtime, actual Kit integration, events, provider connectivity, audio, feedback and generic workflow mechanics |
| [Real-time bidirectional translation and English wire relay](realtime-translation-turn-up.md) | Capability-gated `ES <-> EN` toggle, pre-`AnalyzeContent` English wire relay, and BiDi STT switching |
| [Guided Agent demo mode](guided-agent-demo-mode.md) | Agent-side Back/Advance walkthrough, ordered builds, current-target highlight, deterministic replay, and isolation from live assistance |

## Existing standalone specifications

The [shared cockpit presentation](shared-cockpit-presentation.md) design updates
live/Replay composition and supersedes older layout details where they differ
from the cockpit presentation requirements.

| Order | Specification | Owns |
|---:|---|---|
| 1 | [Single-operator demo console](single-operator-demo-console.md) | Product boundary, lifecycle, UI, state, configuration, and overall acceptance |
| 2 | [Text conversation runtime](text-conversation-runtime.md) | First end-to-end call, participant turns, provider delivery, and reset |
| 3 | [Voice conversation runtime](voice-conversation-runtime.md) | One-microphone two-participant audio, transcription, media lifecycle, and voice proof |
| 4 | [Source extraction and security](source-extraction-and-security.md) | Optum provenance, exclusions, trust boundaries, access, privacy, and deployment safety |
| 5 | [Cockpit UI and design system](cockpit-ui-and-design-system.md) | Three-panel structure, per-type components, styling policy, catalog, and visual acceptance |
| 6 | [Companion-kit migration](companion-kit-migration.md) | Sequenced adoption of companion_event_v1 (M1–M6), card re-typing, and console_event_v1 retirement |
