// Typed degradation notices. Each provider state renders distinctly —
// failures, truncation, unsupported content, and unavailability are never
// coalesced into one generic error (cockpit UI spec). Typed on the kit's
// CompanionStatusPayload (migration M2); "retry may succeed" is derived
// presentation copy, not a wire field. Rendering delegates to the shared
// token-based StatusNotice; the typed state contract stays here.
import type { CompanionStatusPayload } from "@gecx/companion-kit/replay";

import {
  StatusNotice as SharedStatusNotice,
  type StatusNoticeTone,
} from "@/baseline/components/ui/status-notice";

const STATE_TONE: Record<CompanionStatusPayload["state"], StatusNoticeTone> = {
  failed: "error",
  truncated: "warning",
  unavailable: "info",
  unsupported: "info",
};

const STATE_LABEL: Record<CompanionStatusPayload["state"], string> = {
  failed: "Provider failure",
  truncated: "Content shortened",
  unavailable: "Unavailable",
  unsupported: "Unsupported content",
};

export function StatusNotice({ status }: { status: CompanionStatusPayload }) {
  const retryable = status.state === "failed" || status.state === "unavailable";
  return (
    <SharedStatusNotice
      tone={STATE_TONE[status.state]}
      title={`${STATE_LABEL[status.state]} (${status.stage})`}
      data-status={status.state}
    >
      <p className="mt-1">{status.message}</p>
      {retryable ? <p className="mt-1 opacity-70">Retry may succeed.</p> : null}
    </SharedStatusNotice>
  );
}
