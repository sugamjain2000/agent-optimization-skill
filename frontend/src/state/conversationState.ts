// The chrome fold: host-owned state derived from the companion_event_v1
// stream. The kit reducer owns every assist surface (see
// companionState.ts) — since G15-R1 that includes per-operation state
// (`state.operations`) and a derived `isGenerating`; this fold covers
// only what the kit deliberately leaves to the host — the human
// transcript, conversation lifecycle, and media. One stream, one
// sequence; two folds.
import type { CompanionEnvelopeV1, CompanionPayload } from "@gecx/companion-kit/replay";

type P<T extends CompanionPayload["type"]> = Extract<CompanionPayload, { type: T }>;

export type ConversationStage = P<"conversation_state">["stage"];

/** A transcript turn stamped with its envelope's arrival time (the
 * simulator shows per-turn times; the payload itself carries none). */
export type TranscriptTurn = P<"human_message"> & { occurredAt: string; deliveryFailed?: boolean };

/** Ephemeral speech display only; never persisted or sent to Companion. */
export type ProvisionalTranscriptTurn = Pick<TranscriptTurn, "messageId" | "authorRole" | "text"> & { final: boolean };

export interface ChromeView {
  stage: ConversationStage | null;
  failureCode: string | null;
  modality: "text" | "voice" | null;
  transcript: TranscriptTurn[];
  media: Partial<Record<"CALLER" | "ADVOCATE", P<"participant_media">>>;
  latestSequence: number;
  duration?: string;
}

function emptyChromeView(): ChromeView {
  return {
    stage: null,
    failureCode: null,
    modality: null,
    transcript: [],
    media: {},
    latestSequence: 0,
  };
}

function upsertById<T>(list: T[], entry: T, id: (value: T) => string): T[] {
  const index = list.findIndex((candidate) => id(candidate) === id(entry));
  if (index === -1) {
    return [...list, entry];
  }
  const next = [...list];
  next[index] = entry;
  return next;
}

export function foldChrome(events: CompanionEnvelopeV1[]): ChromeView {
  const view = emptyChromeView();
  const ordered = [...events].sort((a, b) => a.sequence - b.sequence);

  let startedAt: number | undefined;
  let endedAt: number | undefined;
  for (const event of ordered) {
    view.latestSequence = Math.max(view.latestSequence, event.sequence);
    const payload = event.payload;

    switch (payload.type) {
      case "conversation_state":
        if (payload.stage === "starting") { startedAt = undefined; endedAt = undefined; }
        if ((payload.stage === "active_text" || payload.stage === "active_voice") && startedAt === undefined) startedAt = Date.parse(event.occurredAt);
        if (payload.stage === "ended" || payload.stage === "failed") endedAt = Date.parse(event.occurredAt);
        view.stage = payload.stage;
        view.failureCode = payload.failureCode ?? null;
        if (payload.modality) {
          view.modality = payload.modality;
        } else if (payload.stage === "active_text") {
          view.modality = "text";
        } else if (payload.stage === "active_voice") {
          view.modality = "voice";
        }
        break;
      case "participant_media":
        view.media = { ...view.media, [payload.speaker]: payload };
        break;
      case "human_message":
        view.transcript = upsertById(
          view.transcript,
          { ...payload, occurredAt: event.occurredAt },
          (entry) => entry.messageId,
        );
        break;
      case "host_delivery_failure": {
        const payloadWithId = payload as { messageId?: string };
        if (payloadWithId.messageId) {
          const index = view.transcript.findIndex((entry) => entry.messageId === payloadWithId.messageId);
          const turn = view.transcript[index];
          if (turn) {
            const next = [...view.transcript];
            next[index] = { ...turn, deliveryFailed: true };
            view.transcript = next;
          }
        }
        break;
      }
      default:
        // Every other payload is an assist surface owned by the kit
        // reducer (companionState.ts); the chrome fold ignores it.
        break;
    }
  }

  if (startedAt !== undefined) {
    const seconds = Math.max(0, Math.floor(((endedAt ?? Date.parse(ordered.at(-1)!.occurredAt)) - startedAt) / 1000));
    view.duration = `${String(Math.floor(seconds / 60)).padStart(2, "0")}:${String(seconds % 60).padStart(2, "0")}`;
  }
  return view;
}
