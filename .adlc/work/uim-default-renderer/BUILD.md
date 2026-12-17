# Run: Native Google UI Modules as the default assistance renderer

- Status: built and locally verified, 2026-09-14; integration approved.
- Goal: Google UIM is the default assistance renderer. Portable mounting,
  lifecycle and event translation live in the Kit; the console owns the
  cockpit, human transcript, composer and call controls. One assistance
  renderer mounts at a time.
- Branch: `feat/shared-cockpit-presentation`, starting HEAD `80f9563`.
- Reference: `aa-companion-voice-pilot`, inspected read-only.

## Completed work

- [x] U1 — Relay contract: citation kind, bounded review parameters and result
  receipts; server-declared edit validation; idempotent gate decisions;
  conflicting decisions rejected; JSON error results become FAILED.
- [x] U2 — Portable UIM host in `middleware/client/src/uim`, React hook and thin
  console wrapper. Shared bridge preserves live and independent Replay behavior.
  Loading/retry, inquiry timeout, cleanup, sources and native submission state
  belong to the Kit.
- [x] U3 — Both renderers stage replies into the agent composer. Actual messages
  enable native summary generation. Tool edits reach the relay unchanged.
  Assistance errors preserve the cockpit. Light/dark/system preference persists
  and follows the existing GECX palette in the host and native module.
- [x] U4 — Main build defaults to `google-ui-modules`; switching remains enabled.
  Existing explicit per-build renderer choices remain supported.
- [x] U5 — Real Google bundle browser tests cover guidance, document/web sources,
  replies, summary, editable proposals, failed receipts, timeout, reset/remount,
  renderer switching, themes and the actual Replay iframe.
- [x] Requirements, QA entries and roadmap row 12 updated.

## Verification

- `make check` passed: 1,081 relay, 181 Kit, 455 frontend, 148 Replay,
  29 Replay distribution and 58 companion-sync tests; hermetic headless run passed.
- Production frontend build passed. Existing large-chunk warning remains.
- Default/switch browser scenario and six real-bundle fixture scenarios passed.
  After correcting the CSS cascade, theme lifecycle and Replay checks passed
  again; computed colors match the vendored GECX tokens in both themes.

## Product decisions and limits

- Suggested replies stage for human review; only Send submits them. Voice has no
  text composer, so native reply insertion is disabled there. Rejected queue
  attempts retain edited drafts. Feedback uses a real guidance ID when known.
- Editable keys are declared per tool server-side, default none.
  `order_new_card.reason` is not enabled because the current tool ignores it.
- The console defaults light; the module follows light/dark/system selection.
- Native Reject and Cancel are absent. Unsupported Summary Edit and failed-tool
  Rerun stay disabled. Reset disposes pending inquiries; it does not claim
  server-side cancellation. Summary rendering uses an opaque local identity.
- Replay remains read-only and independent: inspection and playback issue no
  live Kit writes. Existing native iframe clipboard restrictions are preserved.
- Browser proof uses real Google assets with fixture HTTP responses. Live
  provider execution and an end-to-end SSE stream were not exercised.
- An unknown provider dispatch outcome stays RUNNING with a typed error until
  provider evidence arrives; automatic redispatch is not introduced.

## Integration

Bobby approved committing, opening a PR and merging the accumulated Console work
on September 14, 2026. The shared-cockpit, UIM, Kit/publishing and presenter-voice
changes travel together. `make ci` passed before integration; the PR records the
final checks and merge. Cloud Run packaging remains open in roadmap R6.

September 14 review: Bobby caught custom workflow and supplement panels around
Replay's Google module. Replay now uses the voice pilot's exclusive native
boundary, including native Summary. Native playback, approval, summary, rewind
and failure/retry checks pass. Transcript follow now tracks rendered content;
both nine-beat compatibility replays finish with the final message visible.
The canonical recording format is unchanged; unsupported native fields remain
in Custom UI. Local `make ci` passes; GitHub checks and merge are tracked in PR #9.
