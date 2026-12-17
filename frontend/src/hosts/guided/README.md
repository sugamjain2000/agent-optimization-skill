# Guided click-through

`/guided.html` replays a recorded call and can flip to a live paired call.
There is no hand-written scenario schema here anymore (companion-design-library
L6 retired `pack.ts`'s `DemoPack`/`DemoStep` schema and `packs/`) — the source
of truth is a **recording**: the selected package's real events plus a set of
checkpoints an author adds afterward.

## How it works

1. `GuidedAgentApp` fetches `GET /api/v1/demo` for the selected package's
   `id` and `golden` (a package-relative path, e.g.
   `recordings/declined-card.json`).
2. It then fetches `GET /demo-recordings/{golden}` — served as a static asset by
   `frontend/vite.config.ts`'s `serve-package-json` plugin in both dev and a
   production build (see `docs/guides/demo-build.md`) — and validates it with
   `validateRecording` (`@gecx/companion-kit`).
3. `../../demo-mode/recordingScript.ts`'s `compileRecording` slices the
   recording's flat `events` into one window per checkpoint (by
   `afterSequence`) and confirms every checkpoint's `target` actually
   resolves at that point, using the same Kit reducer and transcript fold the
   live cockpit uses. An unresolved target or malformed recording surfaces as
   a local error — never a silent fallback to different content.
4. `useGuidedDemo` replays the compiled script exactly as before: Back,
   Advance, Restart, and the current-target highlight (`DemoFocus`,
   `targetExists` — `../../demo-mode/DemoFocus.tsx`) are unchanged.

```text
hosts/guided/
├── README.md              this file
├── GuidedAgentApp.tsx      header, Demo mode toggle, Go live toggle
├── GuidedLiveSeat.tsx      the paired agent seat mounted by "Go live"
├── useRecordingScript.ts   fetch /api/v1/demo → fetch the recording → compile
├── useGuidedDemo.ts        replay position, Back/Advance/Restart, target check
├── GuidedDemoControls.tsx  the toolbar
├── GuidedChatComponents.tsx read-only reactive chat slot for replay
└── guided-main.tsx         /guided.html entry
demo-mode/
├── DemoFocus.tsx           DemoFocusTarget, targetExists, the highlight wrapper
└── recordingScript.ts      compileRecording (companion_recording_v1 → GuidedDemoScript)
```

## Go live

The toolbar's **Go live** button swaps the replay for the real paired agent
seat — the same `useRoomEntry` + `PairedCallExperience` (role `agent`)
`join.html` mounts — auto-joining the room and going available so the
presenter never touches the waiting-room UI. **Back to walkthrough** leaves
the room and returns to the replay at the checkpoint it was on: the
`useGuidedDemo` hook stays mounted underneath while live (`GuidedAgentApp`'s
`GuidedDemoHost`), so its position is never lost. The CRM card in live mode
comes from the selected package (`CrmPanel` reads `/api/v1/demo` when no
override is given), exactly as it does in `join.html`.

## Exporting a recording

`GET /api/v1/calls/{id}/export` (agent controller authority, live or
complete) returns the call's agent-visible events as a `companion_recording_v1`
skeleton with empty `checkpoints`:

```json
{
  "schemaVersion": "companion_recording_v1",
  "package": "cymbal-health",
  "golden": null,
  "recordedAt": "2026-09-06T12:00:00Z",
  "events": [ /* companion_event_v1 envelopes, in sequence */ ],
  "checkpoints": []
}
```

To turn an exported call into a playable recording:

1. Export it (from a browser devtools console during or right after the
   call, with the agent tab's session cookie and controller headers, or any
   authenticated HTTP client): `GET /api/v1/calls/{id}/export`.
2. Add `checkpoints`: one entry per moment worth stopping on, in ascending
   `afterSequence` order —
   `{ "id": "<slug>", "title": "<toolbar label>", "afterSequence": <sequence>, "target": { "surface": "<surface>", "entityId": "<id?>" } }`.
   `surface` is one of `transcript`, `guidance`, `workflow`, `gate`, `tools`,
   `reactive`, `replies`, `sentiment`, `summary` (see `DemoFocusTarget` in
   `../../demo-mode/DemoFocus.tsx`); omit `entityId` to highlight the whole
   region. `afterSequence` must land on an event that is actually in the
   file and must not precede the previous checkpoint's.
3. Set `golden` to the recording's own name (matching the filename, without
   `.json`) and commit the file as
   `demo-build/03-build/companion-replay/recordings/<golden>.json`.
4. Point the package manifest at it: `golden = "recordings/<golden>.json"`
   in `demo-build/03-build/front-end/demo.toml`.
5. Reload `/guided.html?mode=demo` and rehearse every checkpoint, Back
   through each one, Restart, and Go live / Back to walkthrough.

`demo-build/demo-example/03-build/companion-replay/recordings/declined-card.json` — the package's
current recording — is a real `companion_recording_v1` export of a live call
on the twin: 19 `companion_event_v1` events and 11 checkpoints (opening,
identity, confirm-match, sop, sop-card, requirements, gate, reissue, summary,
close, wrap-up). It replaced an earlier recording that was compiled from the
retired `delayed-delivery` pack's events; the pack (`pack.ts`, `packs/`) and
the one-off script that compiled it (`compile-recording-from-pack.ts`, run via
`run-compile-recording.mjs`) are gone now that a real recording exists.

## The director

`frontend/src/demo-mode/director/*` (`/demo.html`) is a separate, unrestricted
developer surface for exercising every wire surface on demand — it does not
consume a pack or a recording and is unaffected by this change.

## Checks

Run from the repository root with the pinned fnm Node:

```sh
make frontend-lint frontend-test frontend-knip
fnm exec --using "$(cat .node-version)" npm --prefix frontend run typecheck:source
(cd frontend && fnm exec --using "$(cat ../.node-version)" npm exec -- vite build)
```

`npm run build` must still produce working `guided.html` and `demo.html`
entries. The compiled script's target check catches a malformed or
mis-ordered recording; it does not review the truth of the conversation's
content — that stays a human review of the recording before it is committed.
