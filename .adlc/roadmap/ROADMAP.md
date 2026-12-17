# Roadmap

Every design-lifecycle item in this repository, newest last. Stage is the only
status this index carries (`idea | designed | done | dropped`). A current
`BUILD.md` owns active execution state.

| Title | Stage | Entry | Spec | Build |
|---|---|---|---|---|
| Single-room customer leave-behind | designed | [entry](single-room-customer-leave-behind.md) | [spec](../spec/single-room-customer-leave-behind.md) | Not started |
| Optum Companion/Dialogflow BFF extraction | designed | [entry](optum-companion-bff-extraction.md) | [spec](../spec/optum-companion-bff-extraction.md) | Not started |
| Single-operator Agent Assist demo console | done | [entry](single-operator-agent-assist-demo-console.md) | [index](../spec/README.md) | Done |
| Adopt Optum's versioned Companion Agent YAML | done | [entry](versioned-companion-agent-yaml.md) | Not specified | Done |
| Guided Agent demo mode | designed | [entry](guided-agent-demo-mode.md) | [spec](../spec/guided-agent-demo-mode.md) | Not started |
| Real-time translation turn-up and testing | designed | [entry](realtime-translation-turn-up.md) | [spec](../spec/realtime-translation-turn-up.md) | Not started; shared BFF integration deferred |
| Demo experience | designed | [entry](demo-experience.md) | [spec](../spec/demo-experience.md) | Not started |
| Companion design library | designed | [entry](companion-design-library.md) | [spec](../spec/companion-design-library.md) | this branch, 2026-09-07 |
| Companion Replay in Demo Console and EXEC | designed | [requirements](../../docs/requirements/companion-replay.md) | EARS register is the acceptance authority; no new spec | [run](../work/companion-replay/BUILD.md) |
| Conversation replay with a real Companion backend | idea | [entry](conversation-replay.md) | Not specified | Not started |
| Voice pilot improvements for Demo Console | designed | [port audit](../fix/voice-pilot-port-audit.md); [earlier checklist](voice-pilot-port-candidates.md) | [eleven specs](../spec/README.md#voice-pilot-port-batch); [scope](../deliverable/scope.md) | [build record](../work/voice-pilot-port-candidates/BUILD.md) |
| UIM connector transport (option 3) | designed | — | [spec](../spec/uim-connector-transport.md) | [build record](../work/uim-connector-transport/BUILD.md) |
| Native UI Modules as the default assistance renderer | done | [requirements](../../docs/requirements/frontend-requirements.md#native-assistance-renderer) | implementation in the run | [run](../work/uim-default-renderer/BUILD.md) |
| Replay: one turn per click | idea | [entry](replay-one-turn-per-click.md) | Not specified | Not started |
| Companion source consolidation | done | [entry](companion-source-consolidation.md) | Not specified | Not started |
| Optum extraction assessment | done | [entry](optum-leave-behind-extraction.md) | Not specified | Not started |
| Repository navigation assessment | done | [entry](repository-navigation.md) | Not specified | Not started |
| Move this repo's checks to the work system's verification shape | done | [entry](verification-migration.md) | [spec](../spec/work-system-and-test-lanes.md) | Done |
| Remove custom shadow workflow state machine | done | [entry](remove-shadow-workflow-engine.md) | [spec](../spec/remove-shadow-workflow-engine.md) | Done ([build](../work/modernization-specs/BUILD.md)) |
| Simplify React Companion Kit and Dialogflow normalizer | done | [entry](simplify-react-companion-kit.md) | [spec](../spec/simplify-react-companion-kit.md) | Done ([build](../work/modernization-specs/BUILD.md)) |
| Post-call Firestore call archive and Gemini QA judge | done | [entry](post-call-firestore-and-llm-judge.md) | [spec](../spec/post-call-firestore-and-llm-judge.md) | Done ([build](../work/modernization-specs/BUILD.md)) |
| Delegate live Companion authoring to `companion-sdk` (retain `telephony` here) | done | [entry](delegate-companion-authoring-and-telephony-to-sdk-and-portal.md) | Not specified | Done |
| Work-system and diff-scoped test lane reconciliation | done | [entry](verification-migration.md) | [spec](../spec/work-system-and-test-lanes.md) | Done ([build](../work/tenant-and-workflows-reconciliation/BUILD.md)) |
| Customer tenant identity gate, email attribution, Backplane roster, and public hygiene | done | — | [spec](../spec/customer-tenant-provisioning-and-hygiene.md) | Done ([build](../work/tenant-and-workflows-reconciliation/BUILD.md)) |
| Private GA `CompanionAgentWorkflows` end-to-end delivery (UIM + React stepper + `:publish` `markLive: true`) | done | — | [spec](../spec/companion-workflows-and-uim-delivery.md) | Done ([build](../work/tenant-and-workflows-reconciliation/BUILD.md)) |
| Native `AUTOMATED_AGENT` warm handoff, 95s Bidi ASR rotation, `ParticipantsAsyncClient` cache, and Cymbal seeds | done | — | [spec](../spec/warm-handoff-audio-hardening-and-cymbal-seeds.md) | Done ([build](../work/tenant-and-workflows-reconciliation/BUILD.md)) |
| Backplane journey presets, `JourneyReadinessMatrix` parity with `gecx-demo-console`, and modality matrix verification | done | — | [spec](../spec/backplane-journey-presets-and-readiness-matrix.md) | Done |
