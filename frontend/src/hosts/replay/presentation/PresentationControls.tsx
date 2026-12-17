import { useEffect, useState } from "react";
import { ChevronLeft, ChevronRight, MoreHorizontal } from "lucide-react";
import { Button } from "@/baseline/components/ui/button";
import { Select } from "@/baseline/components/ui/select";
import type { PresentationPlayback } from "./usePresentationPlayback";
import type { ReplayDemoItem } from "./types";

interface PresentationControlsProps {
  playback: PresentationPlayback;
  replayId: string;
  displayName: string;
  description?: string | undefined;
  demoItems?: readonly ReplayDemoItem[] | undefined;
  onSelectDemo?: ((replayId: string) => void) | undefined;
  onModeChange?: (() => void) | undefined;
  inline?: boolean;
  inCallPanel?: boolean;
  checkpointTitle?: string | undefined;
}

export function PresentationControls({ playback, replayId, displayName, description, demoItems = [], onSelectDemo, onModeChange, inline = false, inCallPanel = false, checkpointTitle }: PresentationControlsProps) {
  const [copyStatus, setCopyStatus] = useState("");
  const { pause, back, next } = playback;
  useEffect(() => {
    function keyboard(event: KeyboardEvent) {
      const target = event.target;
      if (event.defaultPrevented || event.altKey || event.ctrlKey || event.metaKey || event.repeat || target instanceof Element && target.closest('input, textarea, select, button, a, summary, [role="button"], [role="tab"], [contenteditable="true"]')) return;
      if (event.key === "ArrowLeft") { event.preventDefault(); back(); }
      if (event.key === "ArrowRight") { event.preventDefault(); next(); }
    }
    window.addEventListener("keydown", keyboard);
    return () => window.removeEventListener("keydown", keyboard);
  }, [back, next]);
  return <nav aria-label="Replay controls" data-replay-controls className={inCallPanel ? "relative flex w-full items-center justify-between gap-1 text-xs text-muted-foreground" : `${inline ? "relative shrink-0" : "absolute bottom-3 right-3 z-20"} flex max-w-full items-center gap-1 rounded-full border bg-card px-2 py-1 text-xs text-muted-foreground shadow-sm hover:text-foreground focus-within:text-foreground`}>
    <Button variant="ghost" size="icon-sm" aria-label="Back" title="Previous beat (Left arrow)" disabled={playback.beatIndex < 0} onClick={back}><ChevronLeft /></Button>
    <span className="px-1 text-xs font-medium tabular-nums text-foreground" aria-label={`Demo step ${playback.beatIndex + 1} of ${playback.total}`} title={checkpointTitle ?? "Ready to begin"}>{playback.beatIndex + 1}/{playback.total}</span>
    <Button variant="ghost" size="icon-sm" aria-label="Next" title="Next beat (Right arrow)" disabled={playback.animating || playback.ended} onClick={next}><ChevronRight /></Button>
    <details className="relative" onToggle={event => { if (event.currentTarget.open) pause(); }}><summary aria-label="Replay options" className="flex cursor-pointer list-none items-center rounded-full p-2 focus-visible:ring-2 focus-visible:ring-ring"><MoreHorizontal className="size-4" /></summary>
      <div className={`absolute right-0 ${inline && !inCallPanel ? "top-full mt-2" : "bottom-full mb-2"} z-30 flex min-w-48 flex-col gap-2 rounded-lg border bg-card p-3 text-foreground shadow-sm`}>
        {description ? <p className="max-w-64 text-xs text-muted-foreground">{description}</p> : null}
    {demoItems.length > 1 && onSelectDemo ? <Select aria-label="Replay demo" value={replayId} className="h-auto max-w-48 border-0 px-1 py-1 text-xs" onChange={event => { pause(); onSelectDemo(event.target.value); }}>
      {demoItems.map(demo => <option key={demo.replayId} value={demo.replayId}>{demo.displayName} · {demo.replayId.slice(0, 4)}…{demo.replayId.slice(-4)}</option>)}
    </Select> : <span className="max-w-40 truncate" title={displayName}>{displayName}</span>}
    <Button variant="ghost" size="xs" className="font-mono text-overline text-muted-foreground" title={replayId} aria-label={`Copy replay UUID ${replayId}`} onClick={() => {
      void navigator.clipboard?.writeText(replayId).then(() => setCopyStatus("Replay UUID copied."), () => setCopyStatus(`Replay UUID: ${replayId}`));
      if (!navigator.clipboard) setCopyStatus(`Replay UUID: ${replayId}`);
    }}>{replayId.slice(0, 4)}…{replayId.slice(-4)}</Button>
        <Button variant="ghost" size="sm" onClick={playback.restart}>Restart</Button>
        {onModeChange ? <Button variant="ghost" size="sm" onClick={() => { pause(); onModeChange(); }}>Step-through view</Button> : null}
      </div>
    </details>
    <span role="status" className="sr-only">{copyStatus}</span>
  </nav>;
}
