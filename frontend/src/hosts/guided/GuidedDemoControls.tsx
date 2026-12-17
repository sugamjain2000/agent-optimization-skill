import { ArrowLeft, ArrowRight, RotateCcw } from "lucide-react";
import type { ReactNode } from "react";

import { Button } from "@/baseline/components/ui/button";
import { StatusChip } from "../../cockpit/chrome/primitives";

interface GuidedDemoControlsProps {
  mode?: "guided" | "replay";
  index: number;
  initialPosition?: -1 | 0;
  total: number;
  title: string;
  error: string | null;
  onBack: () => void;
  onAdvance: () => void;
  onRestart: () => void;
  /** Extra controls (e.g. "Go live") rendered before Back/Advance. */
  extra?: ReactNode;
  inCallPanel?: boolean;
}

export function GuidedDemoControls({ mode = "guided", index, initialPosition = 0, total, title, error, onBack, onAdvance, onRestart, extra, inCallPanel = false }: GuidedDemoControlsProps) {
  const complete = index === total - 1;
  const replay = mode === "replay";
  if (inCallPanel) return <section aria-label="Replay navigation" className="space-y-2">
    <p className="text-xs text-muted-foreground" title={title}>{index < 0 ? "Opening context" : `Step ${index + 1} of ${total}`}</p>
    {error ? <p role="alert" className="text-sm text-destructive">{error}</p> : null}
    <div className="flex flex-wrap items-center gap-2">
      <Button size="sm" variant="outline" disabled={index <= initialPosition || !!error} onClick={onBack}>Back</Button>
      <Button size="sm" disabled={complete || !!error} onClick={onAdvance}>Advance</Button>
      <details className="relative text-xs">
        <summary className="cursor-pointer">Options</summary>
        <div className="absolute bottom-full left-0 z-30 mb-2 flex w-56 max-w-56 flex-col gap-3 rounded-lg border bg-card p-3 shadow-sm">
          {extra}
          <Button variant="ghost" size="sm" onClick={onRestart}>Restart</Button>
        </div>
      </details>
    </div>
  </section>;
  return (
    <section aria-label={replay ? "Replay navigation" : "Guided demo navigation"} className="flex flex-wrap items-center gap-3 border-b bg-card px-4 py-1">
      <div className="min-w-0 flex-1">
        <div className="flex min-w-0 items-center gap-3" aria-live="polite" aria-atomic="true">
          <div className="shrink-0"><StatusChip>{complete ? (replay ? "Replay complete" : "Demo complete") : (replay ? "Scripted playback" : "Guided demo")}</StatusChip></div>
          <span className="shrink-0 text-xs text-muted-foreground">{index < 0 ? "Opening context" : `Step ${index + 1} of ${total}`}</span>
          <h2 className="truncate text-xs font-medium">{title}</h2>
        </div>
        {error ? <p role="alert" className="text-sm text-destructive">{error}</p> : null}
      </div>
      <div className="flex shrink-0 items-center gap-2 [&_button]:h-8 [&_button]:text-xs [&_svg]:size-3.5">
        {extra}
        {(replay || complete || error) && <Button variant="ghost" onClick={onRestart}><RotateCcw data-icon="inline-start" />{replay ? "Restart" : "Restart demo"}</Button>}
        <Button variant="outline" disabled={index <= initialPosition || !!error} onClick={event => { if (event.detail < 2) onBack(); }}><ArrowLeft data-icon="inline-start" />Back</Button>
        <Button disabled={complete || !!error} onClick={event => { if (event.detail < 2) onAdvance(); }}>{replay ? "Advance" : "Advance demo"}<ArrowRight data-icon="inline-end" /></Button>
      </div>
    </section>
  );
}
