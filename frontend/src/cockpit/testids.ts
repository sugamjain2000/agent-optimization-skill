/** Stable `data-testid` names for the contract surfaces.

External drivers — the Playwright scripts under `verify/` — target these
names, never classes or copy. Each name maps to a surface row in
`docs/requirements/cockpit-presentation.md`; renaming one is a contract
change, not a refactor. */
export const tid = {
  /** The composed cockpit shell (three-column grid + chrome bars). */
  cockpit: "cockpit",
  /** The default header chrome row. */
  cockpitHeader: "cockpit-header",
  /** Left-column customer area: screen pop + CRM, or the host's slot. */
  customerPanel: "customer-panel",
  /** Left-column call-controls region (contents vary by surface). */
  callControls: "call-controls",
  /** Center transcript region. */
  transcript: "transcript",
  /** Right-column assist region — UIM or React assist panel inside. */
  assistPanel: "assist-panel",
  /** The caller-role composer inside TurnComposers. */
  composerCaller: "composer-caller",
  /** The agent-role composer inside TurnComposers. */
  composerAgent: "composer-agent",
  /** The Replay playback block inside call controls (recorded surfaces). */
  replayPlayback: "replay-playback",
  /** The single-player mic routing switch: caller leg / muted / agent leg. */
  voiceMicRoute: "voice-mic-route",
  /** The mounted Google UI module host element. */
  uimAssistPanel: "uim-assist-panel",
  /** ReplaySurface status surface: loading, fail-closed error, selector. */
  replayStatus: "replay-status",
} as const;
