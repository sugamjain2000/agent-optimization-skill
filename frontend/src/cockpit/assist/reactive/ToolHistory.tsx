// Chronological tool activity, mirroring the simulator's Tool history
// view: name, time, status, and the bounded result preview (never raw
// provider JSON or tool arguments — contract policy). Typed on the kit's
// ToolExecutionRecord (migration M2); occurredAt/origin are console
// envelope facts joined by the fold.
import type { ToolExecutionRecord } from "@gecx/companion-kit/replay";
import { Wrench } from "lucide-react";

import { cn } from "@/baseline/lib/utils";

import type { ToolHistoryItem } from "../../../state/companionState";
import { DemoFocus } from "@/demo-mode/DemoFocus";

export type { ToolHistoryItem };

const STATE_BADGE: Record<ToolExecutionRecord["state"], string> = {
  COMPLETED: "bg-success/10 text-success",
  FAILED: "bg-destructive/10 text-destructive",
  NEEDS_CONFIRMATION: "bg-warning/10 text-foreground",
  TRIGGERED: "bg-muted text-muted-foreground",
  RUNNING: "bg-muted text-muted-foreground",
  CANCELLED: "bg-muted text-muted-foreground",
};

function timeOf(iso: string): string {
  return new Date(iso).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });
}

export function ToolHistory({ entries }: { entries: ToolHistoryItem[] }) {
  if (entries.length === 0) {
    return (
      <div className="h-full bg-muted p-3">
        <p className="rounded-lg border border-dashed bg-card/50 p-4 text-center text-sm text-muted-foreground">
          No tool activity yet.
        </p>
      </div>
    );
  }

  return (
    <ul data-workspace-scroll className="flex h-full flex-col gap-2 overflow-y-auto bg-muted p-3">
      {entries.map(({ execution, occurredAt, origin }) => (
        <li
          key={execution.executionId}
        >
          <DemoFocus surface="tools" entityId={execution.executionId}>
          <div className="rounded-lg border bg-card p-3 shadow-(--elevation-raised)">
          <div className="flex items-center gap-2 text-sm">
            <Wrench className="size-3.5 shrink-0 text-muted-foreground" />
            <span className="truncate font-medium">{execution.displayName}</span>
            <span
              className={cn(
                "rounded-full px-2 py-0.5 text-xs font-medium",
                STATE_BADGE[execution.state],
              )}
            >
              {execution.state.replace(/_/g, " ").toLowerCase()}
            </span>
            <span className="ml-auto shrink-0 text-xs text-muted-foreground">
              {occurredAt ? `${timeOf(occurredAt)} · ` : ""}
              {origin}
            </span>
          </div>
          {execution.confirmationPrompt ? (
            <p className="mt-1 text-xs text-muted-foreground">{execution.confirmationPrompt}</p>
          ) : null}
          {execution.resultPreview ? (
            <pre className="mt-2 overflow-x-auto whitespace-pre-wrap rounded-md bg-success/10 p-2 text-xs">
              {execution.resultPreview}
            </pre>
          ) : null}
          {execution.error ? (
            <p className="mt-2 rounded-md bg-destructive/10 p-2 text-xs text-destructive">
              {execution.error}
            </p>
          ) : null}
          {execution.truncated ? (
            <p className="mt-1 text-xs text-warning">Result shortened.</p>
          ) : null}
          </div>
          </DemoFocus>
        </li>
      ))}
    </ul>
  );
}
