import { useEffect, useLayoutEffect, useRef } from "react";
import type { CompanionClientState, CompanionEnvelopeV1 } from "@gecx/companion-kit/replay";
import type { AppliedAction } from "@/hosts/replay/presentation/types";
import { AssistPanelView } from "./AssistPanelView";
import { RecordedReactiveChat, type RecordedWelcome } from "./reactive/RecordedReactiveChat";
import { ReplaySummaryView } from "./SummaryView";
import { foldPresentationActions, indicateScriptedInteraction } from "./presentation-actions";
import type { DemoFocusTarget } from "@/demo-mode/DemoFocus";

interface Props {
  focusSurface?: DemoFocusTarget["surface"] | undefined;
  assist: CompanionClientState;
  events: readonly CompanionEnvelopeV1[];
  replayKey: string | number;
  actions: readonly AppliedAction[];
  playing?: boolean;
  approvableExecutionIds?: readonly string[] | undefined;
  onApprove?: ((executionId: string) => void) | undefined;
  onError?: ((message: string) => void) | undefined;
  onReady?: ((ready: boolean) => void) | undefined;
  onManualInspection?: (() => void) | undefined;
  welcome?: RecordedWelcome | undefined;
}

/** A presentation-only inspection surface; replay renders the React workspace. */
export function PresentationAssistPanel({ focusSurface, assist, events, actions, replayKey, onApprove, onReady, onError, welcome, playing = false, approvableExecutionIds = [] }: Props) {
  const state = foldPresentationActions(actions);
  const root = useRef<HTMLElement>(null);
  const current = useRef({ onReady, onError, onApprove, actions, assist, approvableExecutionIds });
  useLayoutEffect(() => { current.current = { onReady, onError, onApprove, actions, assist, approvableExecutionIds }; }, [onReady, onError, onApprove, actions, assist, approvableExecutionIds]);
  const signature = JSON.stringify(state);
  useEffect(() => {
    const next = foldPresentationActions(current.current.actions);
    const button = root.current?.querySelector<HTMLButtonElement>(`[data-presentation-tab="${next.tab === "proactive" ? "reactive" : next.tab}"]`);
    button?.click();
    for (const details of root.current?.querySelectorAll<HTMLDetailsElement>("details[data-presentation-expand]") ?? []) {
      const open = next.expanded.includes(details.dataset.presentationExpand as typeof next.expanded[number]);
      if (open) { const parent = details.parentElement?.closest<HTMLDetailsElement>("details[data-supporting-context]"); if (parent) parent.open = true; }
      if (details.open !== open) details.querySelector<HTMLElement>("summary")?.click();
    }
    // The proactive region stays visible; scroll the region named by the cue.
    const scroll = root.current?.querySelector<HTMLElement>(`[data-presentation-scroll="${next.tab === "proactive" ? "proactive" : "reactive"}"]`);
    // Tab selection commits after the click. Scroll the visible view's own
    // viewport, rather than adding another scroll container around it.
    const frame = requestAnimationFrame(() => {
      const viewport = next.tab === "proactive" ? scroll : [...scroll?.querySelectorAll<HTMLElement>('[data-slot="aui_thread-viewport"], [data-workspace-scroll]') ?? []].find(element => !element.closest("[hidden]"));
      if (viewport) viewport.scrollTop = next.scroll === "bottom" ? viewport.scrollHeight : 0;
    });
    const action = next.action;
    if (action) {
      const selector = action.kind === "tab" ? `[data-presentation-tab="${action.target}"]`
        : action.kind === "expand" ? `[data-presentation-expand="${action.target}"] > summary`
        : action.kind === "scroll" && action.target === "assist" ? "[data-presentation-scroll]" : null;
      if (selector) {
        // Reactive citations are already open beneath their answer. Inspect that
        // source footer instead of requiring a proactive guidance disclosure.
        const reactiveSources = action.kind === "expand" && action.target === "sources" && next.tab === "reactive"
          ? [...root.current?.querySelectorAll<HTMLElement>('[data-presentation-scroll="reactive"] [data-presentation-sources]') ?? []].at(-1) : undefined;
        const target = reactiveSources ?? (action.kind === "scroll" ? scroll : action.kind === "expand" && action.target === "workflow" ? root.current?.querySelector<HTMLElement>("[data-presentation-workflow]") : root.current?.querySelector<HTMLElement>(selector));
        if (target) { target.scrollIntoView?.({ block: "nearest" }); indicateScriptedInteraction(target); }
        else current.current.onError?.(`Replay interaction target unavailable: ${action.kind}.`);
      }
    }
    current.current.onReady?.(true);
    return () => cancelAnimationFrame(frame);
    // Only authored state/seek changes restore inspection, not clock ticks.
  }, [signature, replayKey]);

  useEffect(() => {
    const { actions: latestActions, assist: latestAssist, approvableExecutionIds: latestApprovals } = current.current;
    const action = foldPresentationActions(latestActions).action;
    if (!playing || action?.kind !== "approve") return;
    const gate = Object.values(latestAssist.pendingGates).find(value => value.executionId === action.executionId && value.status === "PENDING");
    if (gate && latestApprovals.includes(action.executionId)) {
      const container = [...root.current?.querySelectorAll<HTMLElement>("[data-replay-gate]") ?? []].find(value => value.dataset.replayGate === action.executionId);
      const approve = [...container?.querySelectorAll<HTMLButtonElement>("button") ?? []].find(value => value.textContent === "Approve");
      if (approve) { indicateScriptedInteraction(approve); approve.click(); }
      else current.current.onError?.("The recorded approval control is unavailable.");
    }
  }, [signature, replayKey, playing]);

  const canDecideGate = (gateId: string) => Object.values(assist.pendingGates).some(gate => gate.gateId === gateId && gate.status === "PENDING" && approvableExecutionIds.includes(gate.executionId));
  return <section ref={root} aria-label="Replay assistance" className="h-full min-h-0">
    <AssistPanelView assist={assist} events={events} selectionKey={replayKey} focusSurface={focusSurface} readOnly
      feedActions={{ canDecideGate, onDecideGate: (gateId, approved) => {
        const gate = Object.values(assist.pendingGates).find(item => item.gateId === gateId);
        if (approved && gate && canDecideGate(gateId)) onApprove?.(gate.executionId);
      } }}
      reactiveChat={<RecordedReactiveChat assist={assist} welcome={welcome} />}
      summaryView={<ReplaySummaryView sections={assist.summary ?? null} requested={state.summaryRequested} replayKey={replayKey} />}
    />
  </section>;
}
