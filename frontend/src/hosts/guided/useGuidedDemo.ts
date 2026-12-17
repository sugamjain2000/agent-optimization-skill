import { companionStateReducer, createInitialState } from "@gecx/companion-kit/replay";
import { useLayoutEffect, useMemo, useRef, useState } from "react";

import { targetExists } from "../../demo-mode/DemoFocus";
import { type GuidedDemoScript } from "../../demo-mode/recordingScript";
import { foldChrome } from "../../state/conversationState";

function replay(script: GuidedDemoScript | null, index: number) {
  const allEvents = script?.checkpoints.flatMap(step => step.events) ?? [];
  const events = script?.checkpoints.slice(0, index + 1).flatMap(step => step.events) ?? [];
  const conversationId = allEvents[0]?.conversationId ?? `recording:${script?.packageId ?? "empty"}`;
  let assist = createInitialState(conversationId);
  const ids = new Set<string>();
  let previousSequence = 0;
  let error: string | null = script && !script.checkpoints.length ? "This walkthrough has no steps." : null;
  for (const event of events) {
    if (event.schemaVersion !== "companion_event_v1" || event.conversationId !== conversationId || ids.has(event.eventId) || event.sequence <= previousSequence) {
      error = "This walkthrough contains an invalid event sequence.";
      break;
    }
    ids.add(event.eventId);
    previousSequence = event.sequence;
    assist = companionStateReducer(assist, event);
  }
  const folded = foldChrome(events);
  const chrome = folded.stage === null && events.length > 0 ? { ...folded, stage: "active_text" as const } : folded;
  const checkpoint = script?.checkpoints[index];
  if (!error && checkpoint && !targetExists(checkpoint.target, assist, chrome)) error = "The current demo target is unavailable.";
  return { assist, chrome, checkpoint, events, error };
}

/** One canonical prefix fold for every recording host. No live client exists. */
export function useGuidedDemo(script: GuidedDemoScript | null, initialPosition: -1 | 0 = 0) {
  const [position, setPosition] = useState({ script, index: initialPosition as number, generation: 0 });
  // React restarts this render immediately; a new recording never displays
  // the old recording's cursor while waiting for an effect.
  if (position.script !== script) setPosition({ script, index: initialPosition, generation: position.generation + 1 });
  const pending = useRef(false);
  const currentPosition = useRef(position);
  const state = useMemo(() => replay(script, position.index), [script, position]);
  useLayoutEffect(() => { currentPosition.current = position; pending.current = false; }, [position]);
  function move(index: number) {
    if (currentPosition.current !== position || pending.current || state.error || index < initialPosition || index >= (script?.checkpoints.length ?? 0) || index === position.index) return;
    pending.current = true;
    setPosition(previous => ({ script, index, generation: previous.generation + 1 }));
  }
  const nextEvents = script?.checkpoints[position.index + 1]?.events ?? [];
  const approvableExecutionIds = Object.values(state.assist.pendingGates).filter(gate => {
    if (gate.status !== "PENDING") return false;
    const transitions = nextEvents.flatMap(event => event.payload.type === "tool_execution" && event.payload.execution.executionId === gate.executionId ? [event.payload.execution.state] : []);
    const running = transitions.indexOf("RUNNING");
    return running !== -1 && transitions.indexOf("COMPLETED", running + 1) !== -1;
  }).map(gate => gate.executionId);
  return {
    ...state, index: position.index, generation: position.generation, total: script?.checkpoints.length ?? 0,
    initialPosition, approvableExecutionIds,
    approve: (executionId: string) => { if (approvableExecutionIds.includes(executionId)) move(position.index + 1); },
    advance: () => move(position.index + 1), back: () => move(position.index - 1),
    restart: () => {
      if (currentPosition.current !== position || pending.current) return;
      pending.current = true;
      setPosition(previous => ({ script, index: initialPosition, generation: previous.generation + 1 }));
    },
  };
}

export type GuidedDemoPlayback = ReturnType<typeof useGuidedDemo>;
