import type { CompanionEnvelopeV1 } from "@gecx/companion-kit/replay";
import type { GuidedDemoScript } from "../../../demo-mode/recordingScript";
import type { PresentationTrack } from "./types";

function object(value: unknown): value is Record<string, unknown> { return typeof value === "object" && value !== null && !Array.isArray(value); }
function exact(value: Record<string, unknown>, keys: string[]) { return Object.keys(value).every(key => keys.includes(key)) && keys.every(key => key in value); }
function integer(value: unknown): value is number { return typeof value === "number" && Number.isSafeInteger(value) && value >= 0; }
function nonempty(value: unknown): value is string { return typeof value === "string" && value.trim().length > 0; }

function actionAvailable(action: Record<string, unknown>, prefix: CompanionEnvelopeV1[], window: CompanionEnvelopeV1[], atMs: number): boolean {
  const payloads = prefix.map(event => event.payload);
  const has = (kind: string) => payloads.some(payload => payload.type === kind);
  const executions = (events: CompanionEnvelopeV1[]) => events.flatMap(event => {
    const payload = event.payload;
    return payload.type === "tool_execution" ? [payload.execution] : (payload.type === "proactive_guidance" || payload.type === "companion_message") ? payload.toolExecutions ?? [] : [];
  });
  if (action.kind === "approve") {
    const last = executions(prefix).filter(execution => execution.executionId === action.executionId).at(-1);
    const states = executions(window).filter(execution => execution.executionId === action.executionId).map(execution => execution.state);
    return atMs === 0 && last?.state === "NEEDS_CONFIRMATION" && has("gate_pending")
      && payloads.some(payload => payload.type === "gate_pending" && payload.gate.executionId === action.executionId)
      && states.length === 2 && states[0] === "RUNNING" && states[1] === "COMPLETED";
  }
  if (action.kind === "create-summary") return !has("summary") && window.some(event => event.payload.type === "summary");
  if (action.kind === "scroll") return action.target === "assist" || has("human_message");
  if (action.kind === "tab") return action.target === "proactive" || action.target === "reactive" && has("operator_inquiry") || action.target === "summary";
  if (action.target === "sources") return payloads.some(payload => payload.type === "proactive_guidance" && !!payload.knowledgeSources?.length || payload.type === "companion_message" && payload.parts.some(part => part.type === "citation"));
  if (action.target === "tool") return executions(prefix).length > 0;
  return action.target === "guidance" ? has("proactive_guidance") : has("workflow_state");
}

/** Reject malformed public descriptors before enabling any playback controls. */
export function parsePresentation(value: unknown, script: GuidedDemoScript): PresentationTrack {
  const invalid = () => new Error("The Replay presentation track does not match its recording.");
  if (!object(value) || !exact(value, ["schemaVersion", "beats"]) || value.schemaVersion !== 1 || !Array.isArray(value.beats) || value.beats.length !== script.checkpoints.length) throw invalid();
  const allEvents = script.checkpoints.flatMap(checkpoint => checkpoint.events);
  let lastSequence = 0;
  let draft: string | null = null;
  let sent = false;
  let draftAtMs = -1;
  let sendAtMs = -1;
  for (const [index, raw] of value.beats.entries()) {
    const checkpoint = script.checkpoints[index];
    if (!checkpoint) throw invalid();
    if (!object(raw) || !exact(raw, ["checkpointId", "durationMs", "cues"]) || raw.checkpointId !== checkpoint.id || !integer(raw.durationMs) || raw.durationMs <= 0 || raw.durationMs > 600_000 || !Array.isArray(raw.cues) || !raw.cues.length || raw.cues.length > 2000) throw invalid();
    let previousTime = -1;
    let revealed = 0;
    const approvals = new Set<string>();
    for (const cue of raw.cues) {
      if (!object(cue) || !integer(cue.atMs) || cue.atMs < previousTime || cue.atMs > raw.durationMs) throw invalid();
      previousTime = cue.atMs;
      switch (cue.kind) {
        case "reveal": {
          if (!exact(cue, ["atMs", "kind", "throughSequence"]) || !integer(cue.throughSequence) || cue.throughSequence <= lastSequence) throw invalid();
          const event = checkpoint.events[revealed];
          if (!event || event.sequence !== cue.throughSequence) throw invalid();
          if (event.payload.type === "human_message" && event.payload.authorRole === "human_agent") {
            if (draft !== event.payload.messageId || !sent || cue.atMs <= sendAtMs) throw invalid();
            draft = null; sent = false;
          }
          lastSequence = cue.throughSequence;
          revealed++;
          break;
        }
        case "draft": {
          if (!exact(cue, ["atMs", "kind", "messageId", "text"]) || !nonempty(cue.messageId) || !nonempty(cue.text) || draft !== null) throw invalid();
          const message = checkpoint.events[revealed];
          if (!message || message.sequence <= lastSequence || message.payload.type !== "human_message" || message.payload.authorRole !== "human_agent" || message.payload.messageId !== cue.messageId || message.payload.text !== cue.text) throw invalid();
          draft = cue.messageId; sent = false; draftAtMs = cue.atMs;
          break;
        }
        case "send":
          if (!exact(cue, ["atMs", "kind", "messageId"]) || !nonempty(cue.messageId) || draft === null || cue.messageId !== draft || sent || cue.atMs <= draftAtMs) throw invalid();
          sent = true; sendAtMs = cue.atMs;
          break;
        case "action": {
          if (!exact(cue, ["atMs", "kind", "action"]) || !object(cue.action)) throw invalid();
          const action = cue.action;
          if (action.kind === "tab") { if (!exact(action, ["kind", "target"]) || !["proactive", "reactive", "summary"].includes(String(action.target))) throw invalid(); }
          else if (action.kind === "expand") { if (!exact(action, ["kind", "target"]) || !["guidance", "workflow", "sources", "tool"].includes(String(action.target))) throw invalid(); }
          else if (action.kind === "scroll") { if (!exact(action, ["kind", "target", "position"]) || !["transcript", "assist"].includes(String(action.target)) || !["top", "bottom"].includes(String(action.position))) throw invalid(); }
          else if (action.kind === "approve") { if (!exact(action, ["kind", "executionId"]) || !nonempty(action.executionId)) throw invalid(); }
          else if (action.kind === "create-summary") { if (!exact(action, ["kind"])) throw invalid(); }
          else throw invalid();
          if (!actionAvailable(action, allEvents.filter(event => event.sequence <= lastSequence), checkpoint.events, cue.atMs)) throw invalid();
          if (action.kind === "approve") {
            const id = String(action.executionId);
            if (approvals.has(id)) throw invalid();
            approvals.add(id);
          }
          break;
        }
        default: throw invalid();
      }
    }
    if (revealed !== checkpoint.events.length || draft !== null) throw invalid();
  }
  return value as unknown as PresentationTrack;
}
