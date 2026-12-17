// The transcript's MessageTail: the live-translation block (when the
// turn has one) plus the per-turn speaker badge and time. Both ride message
// metadata from the runtime.
import { useAuiState } from "@assistant-ui/react";

import { TurnTranslation } from "./TurnTranslation";

export const TURN_PENDING_METADATA_KEY = "turnPending";
export const TURN_TIME_METADATA_KEY = "turnTime";
export const TURN_SPEAKER_METADATA_KEY = "turnSpeaker";

function formatTime(iso: string): string {
  return new Date(iso).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });
}

export function TurnTail({ showSpeakerBadges = true }: { showSpeakerBadges?: boolean } = {}) {
  const role = useAuiState((s) => s.message.role);
  const time = useAuiState(
    (s) => s.message.metadata.custom[TURN_TIME_METADATA_KEY] as string | undefined,
  );
  const pending = useAuiState(
    (s) => s.message.metadata.custom[TURN_PENDING_METADATA_KEY] as string | undefined,
  );
  const speaker = useAuiState(
    (s) =>
      s.message.metadata.custom[TURN_SPEAKER_METADATA_KEY] as
        | "end_user"
        | "human_agent"
        | "virtual_agent"
        | undefined,
  );
  const speakerLabel = !showSpeakerBadges
    ? null
    : speaker === "virtual_agent"
      ? "Virtual Assistant"
      : speaker === "human_agent" || (speaker === undefined && role === "user")
        ? "Agent"
        : "Caller";
  const detail = pending ?? (time ? formatTime(time) : null);

  return (
    <>
      <TurnTranslation />
      {speakerLabel || detail ? (
        <p className="mt-2 text-right text-overline leading-tight text-muted-foreground">
          {speakerLabel}
          {speakerLabel && detail ? ` · ${detail}` : detail}
        </p>
      ) : null}
    </>
  );
}
