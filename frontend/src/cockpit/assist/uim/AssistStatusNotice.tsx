import { StatusNotice } from "@/baseline/components/ui/status-notice";

import type { NotifierStatus } from "./useNotifierToken";

/** Shown in place of Google UI Modules when the notifier route is unconfigured or unreachable, so it never spins forever. */
export function AssistStatusNotice({
  status,
}: {
  status: Extract<NotifierStatus, "unconfigured" | "failed">;
}) {
  return status === "unconfigured" ? (
    <StatusNotice tone="info" title="Agent Assist isn't configured on this server." />
  ) : (
    <StatusNotice tone="warning" title="Agent Assist could not connect.">
      Trying again shortly.
    </StatusNotice>
  );
}
