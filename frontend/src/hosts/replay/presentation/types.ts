/** Portable authored UI effects. No selectors, executable code, or live commands. */
export type ScriptedAction =
  | { kind: "tab"; target: "proactive" | "reactive" | "summary" }
  | { kind: "expand"; target: "guidance" | "workflow" | "sources" | "tool" }
  | { kind: "scroll"; target: "transcript" | "assist"; position: "top" | "bottom" }
  | { kind: "approve"; executionId: string }
  | { kind: "create-summary" };

type PresentationCue = { atMs: number } & (
  | { kind: "reveal"; throughSequence: number }
  | { kind: "draft"; messageId: string; text: string }
  | { kind: "send"; messageId: string }
  | { kind: "action"; action: ScriptedAction }
);
export interface PresentationBeat { checkpointId: string; durationMs: number; cues: PresentationCue[] }
export interface PresentationTrack { schemaVersion: 1; beats: PresentationBeat[] }
export interface AppliedAction {
  id: string;
  action: ScriptedAction;
  /** Earlier checkpoints restore inspection state without repeating the interaction. */
  retained?: boolean | undefined;
}
export interface PresentationSurfaceState {
  tab: "proactive" | "reactive" | "summary";
  /** Derived exclusive Google content selection (default assistant), not a pack
   * field. Seek folds this independently from retained host disclosures. */
  moduleView?: "assistant" | "workflow" | "tools" | undefined;
  expanded: readonly ("guidance" | "workflow" | "sources" | "tool")[];
  scroll?: "top" | "bottom" | undefined;
  summaryRequested?: boolean | undefined;
  action?: (ScriptedAction & { id: string }) | undefined;
}
export interface ReplayDemoItem { replayId: string; displayName: string }
