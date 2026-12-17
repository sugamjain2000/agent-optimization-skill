// The summary as its own workspace view, mirroring the simulator: an
// explicit empty state with a Generate action (MANUAL_CALL trigger), then
// the structured sections once generated. Kit state stores the sections
// record directly.
import type { SummarySectionPayload } from "@gecx/companion-kit/replay";
import { useEffect, useRef, useState } from "react";
import { AlignLeft } from "lucide-react";

import { Button } from "@/baseline/components/ui/button";

import { EmptyState } from "../chrome/primitives";
import { SummaryCard } from "./proactive/SummaryCard";
import { indicateScriptedInteraction } from "./presentation-actions";

/** The Replay clock owns the result. This control only requests its presentation;
 * it never calls a model or writes a chart. Rewind clears the local request. */
export function ReplaySummaryView({ sections, requested = false, replayKey }: {
  sections: SummarySectionPayload["sections"] | null;
  requested?: boolean | undefined;
  replayKey: string | number;
}) {
  const root = useRef<HTMLDivElement>(null);
  const [requestKey, setRequestKey] = useState<string | number | null>(null);
  useEffect(() => {
    const button = root.current?.querySelector<HTMLButtonElement>("button");
    if (requested && !sections && button) {
      indicateScriptedInteraction(button);
      button.click();
    }
  }, [requested, replayKey, sections]);
  return <div ref={root} className="h-full"><SummaryView sections={sections} onGenerate={() => setRequestKey(replayKey)} pending={requestKey === replayKey} actionLabel="Create summary" /></div>;
}

export function SummaryView({
  sections,
  onGenerate,
  pending = false,
  actionLabel = "Generate summary",
}: {
  sections: SummarySectionPayload["sections"] | null;
  onGenerate?: (() => void | Promise<void>) | undefined;
  pending?: boolean | undefined;
  actionLabel?: string | undefined;
}) {
  const generate = async () => {
    try { await onGenerate?.(); } catch { /* The owning host reports the request failure. */ }
  };
  // Same surface as the assistant view (nit review 2026-08-28): the
  // summary is a document on the chat background, not a card on grey.
  if (!sections) {
    return (
      <div className="flex h-full flex-col items-center justify-center gap-3 bg-background p-6">
        <EmptyState
          Icon={AlignLeft}
          title="No summary yet"
          subtitle="Generate a structured summary of the conversation so far."
        />
        <Button type="button" size="sm" className="-mt-2" disabled={!onGenerate || pending} onClick={() => void generate()}>
          {pending ? "Creating summary…" : actionLabel}
        </Button>
        {pending ? <p role="status" className="text-xs text-muted-foreground">Preparing the conversation summary…</p> : null}
      </div>
    );
  }
  return (
    <div data-workspace-scroll className="h-full overflow-y-auto bg-background p-4">
      <SummaryCard sections={sections} />
    </div>
  );
}
