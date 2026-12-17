// The guided host's "Go live" seat: the same paired-room agent seat
// join.html mounts (`useRoomEntry` + `PairedCallExperience`), auto-joining
// and going available so the walkthrough presenter never touches the
// waiting-room UI. "Back to walkthrough" leaves the room and restores the
// replay — companion-design-library L6.
import { ArrowLeft, Radio } from "lucide-react";
import { useEffect, useMemo, useRef } from "react";

import { Button } from "@/baseline/components/ui/button";

import { EmptyState, StatusChip } from "../../cockpit/chrome/primitives";
import { PairedCallExperience } from "../paired/PairedCallExperience";
import { createRoomAccessClient, TAB_CONTROLLER_STORAGE_KEY, type RoomAccessClient } from "../paired/roomApi";
import { useRoomEntry } from "../paired/useRoomEntry";

interface GuidedLiveSeatProps {
  onBack: () => void;
  /** Test seam: inject a fake room client instead of the real HTTP one. */
  client?: RoomAccessClient | undefined;
}

export function GuidedLiveSeat({ onBack, client: injectedClient }: GuidedLiveSeatProps) {
  const client = useMemo(
    () => injectedClient ?? createRoomAccessClient({ controllerStorageKey: TAB_CONTROLLER_STORAGE_KEY }),
    [injectedClient],
  );
  const entry = useRoomEntry({ enabled: true, client });
  const availabilityRequested = useRef(false);

  useEffect(() => {
    if (entry.phase === "idle" && entry.session === null && !entry.actionPending) void entry.join("agent");
  }, [entry, entry.phase, entry.session, entry.actionPending]);

  useEffect(() => {
    // `presence` only ever populates from an explicit `setAvailable` call
    // (there is no presence fetch on join) — request it once per session
    // and let a retry come from the presence poll's own error notice
    // rather than looping this effect on failure.
    if (entry.session === null) {
      availabilityRequested.current = false;
      return;
    }
    if (entry.presence !== null || entry.actionPending || availabilityRequested.current) return;
    availabilityRequested.current = true;
    void entry.setAvailable(true);
  }, [entry, entry.session, entry.presence, entry.actionPending]);

  function backToWalkthrough() {
    void entry.leave();
    onBack();
  }

  const statusLabel = entry.call !== null
    ? `Call ${entry.call.state}`
    : entry.phase === "loading"
      ? "Connecting"
      : entry.phase === "unavailable"
        ? "Room unavailable"
        : entry.presence?.state === "available"
          ? "Waiting for a caller"
          : "Going available";

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="flex items-center justify-between gap-3 border-b bg-card px-4 py-1">
        <Button variant="ghost" size="sm" disabled={entry.authority === null && entry.call !== null} onClick={backToWalkthrough}>
          <ArrowLeft data-icon="inline-start" aria-hidden="true" />
          Back to walkthrough
        </Button>
        <StatusChip>{statusLabel}</StatusChip>
      </div>
      {entry.notice ? <p role="alert" className="border-b bg-card px-4 py-2 text-sm leading-6">{entry.notice.message}</p> : null}
      {entry.call !== null ? (
        <PairedCallExperience role="agent" entry={entry} client={client} />
      ) : (
        <div className="flex flex-1 items-center justify-center">
          <EmptyState
            Icon={Radio}
            title="Waiting for a live call"
            subtitle="Stay on this screen — a call connects automatically once a caller joins the room."
          />
        </div>
      )}
    </div>
  );
}
