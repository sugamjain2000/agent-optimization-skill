# Replay through the notifier

Spec, 2026-09-16. Work package C of the [UIM connector transport port](uim-connector-transport.md);
read that first for the shared contract, the invariants, and the placement
decision this spec depends on.

## Outcome

A presenter opens the replay host, picks a pack, and watches the Google UI
Modules surface play the recorded conversation through the real transport —
Socket.IO notifier rooms, module-initiated proxy calls — instead of a
fabricated in-page bus. The player moves forward and backward by beat, and
scripted private questions return their authored answers.

## What this replaces

`frontend/src/cockpit/assist/uim/replay-frame.ts` and `UimReplayPanel.tsx` —
deleted in package B — mounted a bare module and puppet-drove it with
`bootstrapConversation`/`publishTranscriptTurn`/`pushProactiveSuggestions`/
`pushReactiveTurns`. That path rendered states the real connector can never
produce and is gone. The React `PresentationPlayer` path is untouched by this
spec and remains the non-UIM replay surface.

## Placement

Everything new lives in `middleware/replay` (`companion_replay`) plus the
vendored `replay/hosts` frontend surface:

- `companion_replay/uim_runtime/` — the self-contained replay UIM runtime:
  - `notifier.py` — Socket.IO rooms keyed by the synthetic conversation name;
    authenticated joins; verbatim envelope relay; `wait_for_join` for rewind.
    Same URL/event contract as the gateway's live notifier
    (`/api/v1/uim`, `api/v1/uim/socket.io`, `POST /api/v1/uim/notifier-token`),
    independent implementation — replay authorizes any authenticated join to a
    live replay room and relays only synthetic content.
  - `proxy.py` — local-only answers for every module call: canned
    conversation/participant reads, `analyzeContent` answered from the pack's
    reply table, `answerRecords`/`:complete` canned writes. No upstream exists
    here; there is nothing to forward to.
  - `player.py` — the cursor/beats/seek/play/pause engine below.
- The compiler gains an emit step (`compiler.py` or a sibling module):
  authored pack → ordered notifier envelopes, the tape.
- `frontend/src/hosts/replay/` regains a UIM panel (the vendored
  `replay/hosts` unit) mounting the module against the replay runtime; the
  transport controls (previous beat / play·pause / next beat / restart) live
  there.

The gateway's live notifier/proxy and this runtime never call each other.
Same contract, two owners — the split is what lets the exec demo vendor the
whole slice.

**Distribution manifests:** the vendored units are enumerated by
`repo-tooling/distribution/replay-*.json`/`*.toml`. The new
`uim_runtime/` package and the new host panel files must be added to the
relevant manifests (`replay-service`, `replay-models`, `replay-hosts`,
`replay-python-init` as applicable) or downstreams receive an incomplete
slice — the vendor tool only ships listed paths.

## Pack → envelope mapping

The compiler emits provider-shaped payloads, one per step, with `{conversation}`
placeholders the player substitutes at bind time:

| Authored model | Notifier envelope |
|---|---|
| conversation start/end | `conversation-lifecycle-event` (started / finished) |
| transcript turn | `new-message-event` with the participant message |
| `Guidance` (title/action/steps/cites) | `humanAgentSuggestionResults` proactive suggestion |
| `Tool` (state `needs-confirmation`) | suggestion carrying the tool's confirmation gate |
| `Tool` (completed/failed) | the gate's resolved state event |
| `Ask` inside a `Guidance` | scripted reply row: `question` → `answer` |
| `ChecklistMove`/`WorkflowStep` | workflow-state event payload |
| `Summary` | summary suggestion payload |
| `Beat` | checkpoint marker — a cursor target, not an envelope |

`Ask` rows compile into the player's reply table. The replay proxy answers a
private `analyzeContent` by exact match, substring match, or normalized
token-overlap fallback (`>= 2` tokens and `>= 60%` overlap) on
`textInput.companionQuery`; unmatched queries return an empty result — the
pack only answers what it authored.

## Interactive workflow stepper and wire hardening (`AADC-001`)

`companion_replay/uim_runtime/` implements the full Private GA `CompanionAgentWorkflow` wire and interactive stepper contract without modifying pinned `middleware/replay/recording-shapes/` fixtures:

- **`workflow_wire.py`:** Emits protobuf-clean `workflowState` (`systemAction.cesToolSpec` without `messageSuggestionConfig`, `endWorkflowStep` without `actions`, `informationCollectionAction` `stringType: {}`), co-locates `suggestedWorkflows` on workflow steps, splits `COMPLETED` workflows into `[wf_guidance, closing_guidance]`, emits `guidances: []` and `workflowState: {}` on tool-only outcomes, and resolves `effective_cue_replies` (`verbatim` boolean guard) during `compile_replay_beats`.
- **`workflow_state.py` (`reduce_replay_workflow_action`):** Reduces UIM `:analyzeContent` (`companionSuggestionInput.workflowState`) and `POST /api/replay/uim/workflow-action` (`start_workflow`, `complete_step`, `skip_step`, `revert_step`, `edit_variables`, `exit_workflow`), persists `RUNNING` workflows and `stepVariables` across intermediate coaching beats, restores `_Mark.active_workflow_json` on rewind, and confirms `/answerRecords/local-tool-*` HITL gates locally.

## Cursor and navigation

Ported verbatim from the pilot (`backend/portal/replay.py` semantics):

- The player holds a step cursor and per-step marks capturing session view
  state (delivered events, messages, lifecycle/error fields).
- Forward seek delivers the missing steps to the joined module.
- Backward seek truncates state to the target mark, drops truncated steps'
  dedup keys, remounts the module (the frontend keys the mount by epoch),
  waits for the fresh join via `wait_for_join`, and re-delivers the prefix —
  the module re-renders exactly the prefix through the real path.
- Play honors the pack's authored pacing; pause holds position; restart seeks
  to zero. A play issued while a prefix refresh runs waits for it.
- The React presentation's own navigation model is unchanged; this spec does
  not alter `PresentationPlayer`.

## Boundaries

- Packs, admission validation, SHA-256 artifact identity, and recording-shapes
  fixtures are unchanged. The compiler emit step is additive.
- The replay room carries only synthetic content; no pack byte reaches a real
  conversation, and no real conversation binds a replay session.
- The kit is untouched: the module consumes the connector the same way it does
  live — that parity is the point.

## Verification

- `companion_replay` tests: pack→envelope compilation, reply matching,
  seek/truncate/restore, dedup-key cleanup, remount-join ordering.
- A `verify/` script: real browser opens the replay host, a pack plays
  through the notifier, a scripted ask returns its authored answer, rewind
  drops a later gate card, forward restores it, restart works.
- Verified lines land on the replay requirement rows this touches.
