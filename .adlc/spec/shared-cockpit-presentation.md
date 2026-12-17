# Shared cockpit presentation

## Summary

Use one React cockpit presentation for live, step-through and timed Replay.
Polish the customer fields, call controls and transcript using Optum's existing
visual treatment. Playback controls operate that shared UI.

## Scope

Authority: Bobby's September 10, 2026 instruction to proceed through requirements,
spec and build. The updated [cockpit requirements](../../docs/requirements/cockpit-presentation.md)
own the design: SHELL-03/06/07, LEFT-02, CALL-01/21, MID-01/03/04/06/07 and VAR-02/06.
Preserve the remaining cockpit requirements. No Optum edits, right-panel visual
redesign, backend changes or implementation of the separate conversation-replay
roadmap item are included.

## Architecture and data flow

- Keep `CockpitView` as the shared shell. Live adapters provide live state and
  callbacks; Replay adapters provide the selected event prefix and local actions.
- Extract the controls' visible frame and buttons from `ControlsPanel` for use
  by `ReplayCallControls`. Keep session operations in the existing live host.
- Use `TurnComposers` for recorded drafts as well as live input. Keep the
  agent/customer role mapping in `useTranscriptRuntime` and render speaker/time
  metadata in `TurnTail`.
- Give the baseline `Thread` explicit message-action and scroll options.
  Read-only prevents mutation; it no longer changes headers, spacing or Copy.
- Use `AssistPanelView` and `ProactiveFeed` for live and both React Replay
  paths. Extract timed Replay's interaction effects into its adapter, with
  shared tab/disclosure targets. Preserve guidance history, workflow content,
  sources, tool history and the resizable divider.
- Share the reactive composer and welcome presentation while keeping live
  speech/package hooks out of the Replay distribution. Preserve the Google
  module adapter and authored `playback.json` cue format.
- Keep the existing GECX tokens and extend shared React components only.
  Update the existing Replay export file list for any extracted components.

## Invariants

Recorded playback never starts a live call, sends a provider request or exposes
future events after rewind. Both speakers retain Copy and recorded timestamps.
Host overrides, live callbacks, Google modules and existing authored recordings
remain supported. Unavailable actions are disabled rather than implemented with
fake backend results. The core call-control list stays unchanged.

## Verification

- Existing transcript/component tests plus focused coverage for Copy, immutable
  messages, shared draft input, guidance history and recorded approvals.
- `make frontend-lint frontend-typecheck frontend-test frontend-knip`, Replay
  distribution audit, and production build.
- Existing Replay service, coverage and timed-presentation browser suites;
  existing hermetic presenter test for the live host.
- Inspect the fixture catalog, then the existing example Replay at 1280×800
  and 1440×900. Exercise Copy, Next, Back, play/pause, tabs and rewind.
- Run `make ci` before delivery. Report browser and automated results in the
  task; visual acceptance remains Bobby's review of localhost.
