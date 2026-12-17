import { companionStateReducer, createInitialState } from "@gecx/companion-kit/replay";
import type { GuidedDemoScript } from "../../../demo-mode/recordingScript";
import { foldChrome } from "../../../state/conversationState";
import type { AppliedAction, PresentationTrack } from "./types";

/** State is reconstructed from a local position, never from replaying commands. */
export function presentationFrame(script: GuidedDemoScript, track: PresentationTrack, beatIndex: number, elapsedMs: number) {
  const allEvents = script.checkpoints.flatMap(beat => beat.events);
  let throughSequence = 0;
  let draft: { messageId: string; text: string } | null = null;
  let sentMessageId: string | null = null;
  const actions: AppliedAction[] = [];
  for (const [index, beat] of track.beats.entries()) {
    if (index > beatIndex) break;
    for (const [cueIndex, cue] of beat.cues.entries()) {
      if (index === beatIndex && cue.atMs > elapsedMs) break;
      if (cue.kind === "reveal") {
        throughSequence = cue.throughSequence;
        const message = allEvents.find(event => event.sequence === cue.throughSequence);
        if (message?.payload.type === "human_message" && message.payload.messageId === draft?.messageId) { draft = null; sentMessageId = null; }
      }
      if (cue.kind === "draft") { draft = { messageId: cue.messageId, text: cue.text }; sentMessageId = null; }
      if (cue.kind === "send") sentMessageId = cue.messageId;
      if (cue.kind === "action") actions.push({ id: `${beat.checkpointId}:${cueIndex}`, action: cue.action, retained: index < beatIndex });
    }
  }
  const events = allEvents.filter(event => event.sequence <= throughSequence);
  const assist = events.reduce(companionStateReducer, createInitialState(allEvents[0]?.conversationId ?? `replay:${script.packageId}`));
  const folded = foldChrome(events);
  const chrome = folded.stage === null && events.length ? { ...folded, stage: "active_text" as const } : folded;
  return { events, assist, chrome, draft, sentMessageId, actions, throughSequence };
}

/** Only the immediately upcoming canonical window can authorize local approval UI. */
export function eligiblePresentationApprovals(script: GuidedDemoScript, throughSequence: number, assist: ReturnType<typeof createInitialState>): string[] {
  const window = script.checkpoints.find(checkpoint => checkpoint.events.some(event => event.sequence > throughSequence));
  if (!window) return [];
  return Object.values(assist.pendingGates).filter(gate => {
    if (gate.status !== "PENDING") return false;
    const execution = assist.toolExecutions.find(item => item.executionId === gate.executionId);
    if (execution?.state !== "NEEDS_CONFIRMATION") return false;
    const states = window.events.flatMap(event => event.sequence > throughSequence && event.payload.type === "tool_execution" && event.payload.execution.executionId === gate.executionId ? [event.payload.execution.state] : []);
    return states.length === 2 && states[0] === "RUNNING" && states[1] === "COMPLETED";
  }).map(gate => gate.executionId);
}
