// Compiles a validated companion_recording_v1 into the checkpoint-sliced
// script the guided click-through (and the director's recording stepper)
// replay through the kit's pure canonical reducer. Replaces pack.ts's
// compileDemoPack: the source of truth is now a recorded call, not a
// hand-written DemoPack (companion-design-library L6).
import { createInitialState, companionStateReducer, type CompanionEnvelopeV1, type CompanionRecordingV1 } from "@gecx/companion-kit/replay";

import { foldChrome } from "../state/conversationState";
import { targetExists, type DemoFocusTarget } from "./DemoFocus";

export interface GuidedDemoCheckpoint {
  id: string;
  title: string;
  target: DemoFocusTarget;
  /** This checkpoint's own new events — the cumulative window up to and
   * including this checkpoint is every prior checkpoint's events plus these. */
  events: CompanionEnvelopeV1[];
}

export interface GuidedDemoScript {
  packageId: string;
  golden: string | null;
  checkpoints: GuidedDemoCheckpoint[];
}

function isDemoFocusTarget(value: { surface: string; entityId?: string | undefined }): value is DemoFocusTarget {
  return ["transcript", "guidance", "workflow", "gate", "tools", "reactive", "replies", "sentiment", "summary", "notices"].includes(
    value.surface,
  );
}

/**
 * Slice a validated recording's flat event list into per-checkpoint
 * windows and confirm every checkpoint's target actually resolves at that
 * point in the conversation — the same validation `compileDemoPack` applied
 * to hand-written packs, now applied to a recorded call. Never connects.
 */
export function compileRecording(recording: CompanionRecordingV1): GuidedDemoScript {
  if (!recording.checkpoints.length) throw new Error("Recording: no checkpoints to replay.");

  let assist = createInitialState(recording.events[0]?.conversationId ?? `recording:${recording.package}`);
  const history: CompanionEnvelopeV1[] = [];
  let cursor = 0;
  const checkpoints = recording.checkpoints.map((checkpoint, index): GuidedDemoCheckpoint => {
    const target = { ...checkpoint.target, entityId: checkpoint.target.entityId ?? undefined };
    if (!isDemoFocusTarget(target)) {
      throw new Error(`Recording: checkpoint ${checkpoint.id} has an unsupported target surface.`);
    }
    const events = recording.events.filter(event => event.sequence > cursor && event.sequence <= checkpoint.afterSequence);
    if (!events.length) throw new Error(`Recording: checkpoint ${checkpoint.id} carries no new events.`);
    if (events.at(-1)?.sequence !== checkpoint.afterSequence) throw new Error(`Recording: checkpoint ${checkpoint.id} must end at an event sequence.`);
    cursor = checkpoint.afterSequence;
    for (const event of events) {
      assist = companionStateReducer(assist, event);
      history.push(event);
    }
    if (!targetExists(target, assist, foldChrome(history))) {
      throw new Error(`Recording: unresolved target at checkpoint ${checkpoint.id} (step ${index + 1}).`);
    }
    return { id: checkpoint.id, title: checkpoint.title, target, events };
  });
  if (cursor !== recording.events.at(-1)?.sequence) throw new Error("Recording: checkpoints must cover every event.");
  return { packageId: recording.package, golden: recording.golden, checkpoints };
}
