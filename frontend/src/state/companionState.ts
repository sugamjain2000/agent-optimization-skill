// The assist fold and its read selectors: companion_event_v1 envelopes
// fold through the kit's own reducer — the console holds no assist state
// of its own. Chrome state folds separately in conversationState.ts.
import {
  companionStateReducer,
  createInitialState,
  type CompanionClientState,
  type CompanionEnvelopeV1,
  type ToolExecutionRecord,
} from "@gecx/companion-kit/replay";

export type { CompanionClientState };

export function foldAssist(events: CompanionEnvelopeV1[]): CompanionClientState {
  const ordered = [...events].sort((a, b) => a.sequence - b.sequence);
  const conversationId = ordered[0]?.conversationId ?? "conv_none";
  return ordered.reduce(companionStateReducer, createInitialState(conversationId));
}

export interface ToolHistoryItem {
  execution: ToolExecutionRecord;
  /** From the record's executedAt when the wire provides it. */
  occurredAt?: string | undefined;
  origin: "proactive" | "reactive";
}

/**
 * The tool-history view over kit state (the kit already aggregates
 * `tool_execution` telemetry — do not duplicate it). Origin derives from
 * where the execution also appears: attached to a reactive answer →
 * reactive; otherwise proactive.
 */
export function selectToolHistory(state: CompanionClientState): ToolHistoryItem[] {
  const reactiveIds = new Set(
    state.reactiveThread.flatMap((message) =>
      (message.toolExecutions ?? []).map((execution) => execution.executionId),
    ),
  );
  return state.toolExecutions.map((execution) => ({
    execution,
    occurredAt: execution.executedAt ?? undefined,
    origin: reactiveIds.has(execution.executionId) ? "reactive" : "proactive",
  }));
}
