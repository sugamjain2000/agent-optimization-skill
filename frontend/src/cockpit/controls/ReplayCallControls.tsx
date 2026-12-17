import type { CompanionEnvelopeV1 } from "@gecx/companion-kit/replay";
import type { ReactNode } from "react";

import { foldChrome } from "../../state/conversationState";
import { CallControlsView } from "./CallControlsView";

const STAGES = { starting: "Starting", active_text: "Connected", active_voice: "Connected", ending: "Ending", ended: "Ended", failed: "Failed" };

/** Recorded call facts only. These buttons never own a session or playback. */
export function ReplayCallControls({ events, children }: { events: CompanionEnvelopeV1[]; children?: ReactNode | undefined }) {
  const chrome = foldChrome(events);
  const start = events.find(event => event.payload.type === "conversation_state" && (event.payload.stage === "active_text" || event.payload.stage === "active_voice"));
  const end = events.find(event => event.payload.type === "conversation_state" && (event.payload.stage === "ended" || event.payload.stage === "failed"));
  const last = end ?? events.at(-1);
  const seconds = start && last ? Math.max(0, Math.floor((Date.parse(last.occurredAt) - Date.parse(start.occurredAt)) / 1000)) : 0;
  const duration = `${String(Math.floor(seconds / 60)).padStart(2, "0")}:${String(seconds % 60).padStart(2, "0")}`;
  const status = chrome.stage ? `${STAGES[chrome.stage]} · ${chrome.modality === "voice" ? "Voice" : chrome.modality === "text" ? "Text" : "—"} · ${start ? duration : "—"}` : events.length ? "Call state not recorded" : "Not started";
  return <CallControlsView status={status} statusLabel="Recorded call status"
    muted={chrome.modality === "voice" ? !!chrome.media.ADVOCATE?.muted : undefined}
    error={chrome.failureCode ? "Recorded call failed." : null}>{children}</CallControlsView>;
}
