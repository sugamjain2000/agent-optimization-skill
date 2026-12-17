import { useCallback, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { TurnComposers } from "../../../cockpit/transcript/TurnComposers";
import { Button } from "@/baseline/components/ui/button";
import { CockpitView, type CockpitViewProps } from "../../../cockpit/CockpitView";
import { indicateScriptedInteraction } from "../../../cockpit/assist/presentation-actions";
import { PresentationAssistPanel } from "../../../cockpit/assist/PresentationAssistPanel";
import type { RecordedWelcome } from "../../../cockpit/assist/reactive/RecordedReactiveChat";
import type { GuidedDemoScript } from "../../../demo-mode/recordingScript";
import type { PresentationTrack, ReplayDemoItem } from "./types";
import { usePresentationPlayback, type PresentationPlayback } from "./usePresentationPlayback";
import { eligiblePresentationApprovals } from "./playback";
import { PresentationControls } from "./PresentationControls";
import { ReplayCallControls } from "../../../cockpit/controls/ReplayCallControls";

export interface PresentationPlayerProps extends Omit<CockpitViewProps, "assist" | "chrome" | "assistPanel" | "demoTarget" | "onSendTurn" | "readOnly" | "transcriptComposer"> {
  script: GuidedDemoScript;
  presentation: PresentationTrack;
  replayId: string;
  displayName: string;
  description?: string | undefined;
  demoItems?: readonly ReplayDemoItem[] | undefined;
  onSelectDemo?: ((replayId: string) => void) | undefined;
  onModeChange?: (() => void) | undefined;
  welcome?: RecordedWelcome | undefined;
  /** Optional host header slot. Playback still has one owner and one clock. */
  controlsContainer?: HTMLElement | null | undefined;
}

/** Convenience host for a recording that owns its own playback lifecycle. */
export function PresentationPlayer({ script, presentation, ...view }: PresentationPlayerProps) {
  const playback = usePresentationPlayback(script, presentation);
  return <PresentationPlayerView {...view} script={script} playback={playback} />;
}

export interface PresentationPlayerViewProps extends Omit<PresentationPlayerProps, "presentation"> {
  playback: PresentationPlayback;
}

/** A host-owned clock lets journey controls inspect and pause this exact prefix. */
export function PresentationPlayerView({ script, playback, replayId, displayName, description, demoItems, onSelectDemo, onModeChange, welcome, controlsContainer, className, ...view }: PresentationPlayerViewProps) {
  const root = useRef<HTMLDivElement>(null);
  const [error, setError] = useState<string | null>(null);
  const { pause } = playback;
  const fail = useCallback((message: string) => { setError(message); pause(); }, [pause]);
  const lastTranscriptScroll = playback.actions.filter(item => item.action.kind === "scroll" && item.action.target === "transcript").at(-1);
  const transcriptScrollId = lastTranscriptScroll?.id;
  const transcriptScrollPosition = lastTranscriptScroll?.action.kind === "scroll" ? lastTranscriptScroll.action.position : undefined;
  const lastMessage = playback.chrome.transcript.at(-1);
  useEffect(() => {
    const area = root.current?.querySelector<HTMLElement>('.gecx-human-thread [data-slot="aui_thread-viewport"]');
    if (!area) {
      if (!transcriptScrollId) return;
      const missing = requestAnimationFrame(() => fail("Replay transcript scroll target is unavailable."));
      return () => cancelAnimationFrame(missing);
    }
    let frame = 0;
    const follow = () => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => {
        area.scrollTop = transcriptScrollPosition === "top" ? 0 : area.scrollHeight;
      });
    };
    // The transcript runtime can commit messages after this host's effect.
    // Follow their rendered size, including wrapping, until manual inspection.
    const observer = new ResizeObserver(follow);
    observer.observe(area);
    if (area.firstElementChild) observer.observe(area.firstElementChild);
    const stop = () => { observer.disconnect(); cancelAnimationFrame(frame); };
    const manualEvents = ["wheel", "pointerdown", "touchstart", "keydown"] as const;
    for (const event of manualEvents) area.addEventListener(event, stop, { passive: true });
    follow();
    return () => {
      stop();
      for (const event of manualEvents) area.removeEventListener(event, stop);
    };
  }, [transcriptScrollId, transcriptScrollPosition, playback.generation, lastMessage?.messageId, lastMessage?.text, fail]);
  useEffect(() => {
    if (!transcriptScrollId) return;
    const area = root.current?.querySelector<HTMLElement>('.gecx-human-thread [data-slot="aui_thread-viewport"]');
    if (area) indicateScriptedInteraction(area);
  }, [transcriptScrollId, playback.generation]);
  const pendingIds = eligiblePresentationApprovals(script, playback.throughSequence, playback.assist);
  const checkpoint = script.checkpoints[playback.beatIndex];
  const focusSurface = checkpoint?.target.surface;
  const inCallPanel = !controlsContainer && !view.controls;
  const controls = <PresentationControls playback={error ? { ...playback, next: () => undefined } : playback} replayId={replayId} displayName={displayName} description={description} demoItems={demoItems} onSelectDemo={onSelectDemo} onModeChange={onModeChange} inline={!!controlsContainer} inCallPanel={inCallPanel} checkpointTitle={checkpoint?.title} />;
  return <div ref={root} className={className ?? "relative flex min-h-0 flex-1 flex-col"}
    onPointerDownCapture={event => { if (event.isTrusted && !(event.target as Element).closest("[data-replay-controls]")) playback.pause(); }}
    onWheelCapture={event => { if (event.isTrusted) playback.pause(); }}
    onKeyDownCapture={event => { if (event.isTrusted && (["Enter", " ", "ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown", "Home", "End", "PageUp", "PageDown"].includes(event.key)) && (event.target as Element).closest('button, summary, input, textarea, select, [role="tab"]') && !(event.target as Element).closest("[data-replay-controls]")) playback.pause(); }}>
    {error ? <div role="alert" className="flex items-center gap-2 border-b bg-card p-2 text-xs text-destructive">{error}<Button size="xs" variant="outline" onClick={() => { setError(null); playback.seek(playback.beatIndex, playback.elapsedMs); }}>Retry replay position</Button></div> : null}
    <CockpitView {...view} presentationFocus={focusSurface} className="min-h-0 flex-1" assist={playback.assist} chrome={playback.chrome} readOnly transcriptScrollManaged
      controls={view.controls ?? <ReplayCallControls events={playback.events}>{inCallPanel ? controls : null}</ReplayCallControls>}
      transcriptComposer={<TurnComposers policy={{ caller: "hidden", agent: "readonly" }} readOnlyPlaceholder="Type a message…" agentDraft={playback.draft?.text ?? ""} sending={!!playback.sentMessageId} />}
      assistPanel={<PresentationAssistPanel focusSurface={focusSurface} assist={playback.assist} events={playback.events} actions={playback.actions} playing={playback.playing} replayKey={playback.generation} welcome={welcome} approvableExecutionIds={pendingIds} onError={fail} onReady={playback.setReady} onManualInspection={playback.pause} />} />
    {controlsContainer ? createPortal(controls, controlsContainer) : inCallPanel ? null : controls}
  </div>;
}
