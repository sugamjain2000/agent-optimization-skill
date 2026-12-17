import { createContext, useContext, useLayoutEffect, useRef, type ReactNode } from "react";

import type { CompanionClientState } from "@gecx/companion-kit/replay";

import { cn } from "@/baseline/lib/utils";

import type { ChromeView } from "../state/conversationState";

/** What a checkpoint (guided recording or director) highlights. Mirrors the
 * kit's recording `RecordingFocusTarget` shape (companion-design-library L6). */
export interface DemoFocusTarget {
  surface: "transcript" | "guidance" | "workflow" | "gate" | "tools" | "reactive" | "replies" | "sentiment" | "summary" | "notices";
  entityId?: string | undefined;
}

export const DemoFocusContext = createContext<DemoFocusTarget | null>(null);

/** Does this target currently resolve against the live assist state and
 * transcript? Used to validate a compiled recording's checkpoints, and to
 * detect an unavailable target mid-replay. */
export function targetExists(target: DemoFocusTarget, assist: CompanionClientState, chrome: ChromeView): boolean {
  switch (target.surface) {
    case "guidance": return assist.guidances.some(item => item.id === target.entityId);
    case "workflow": return !!assist.workflow && assist.workflow.workflowId === target.entityId;
    case "gate": return Object.values(assist.pendingGates).some(item => item.gateId === target.entityId);
    case "tools": return assist.toolExecutions.some(item => item.executionId === target.entityId);
    case "reactive": return assist.reactiveThread.some(item => item.id === target.entityId);
    case "transcript": return !target.entityId && chrome.transcript.length > 0;
    case "notices": return !target.entityId && !!assist.statuses?.length;
    case "summary": return !target.entityId && !!assist.summary;
    case "sentiment": return !target.entityId && !!assist.sentiment;
    case "replies": return !target.entityId && !!assist.smartReplies?.length;
    default: return false;
  }
}

/** Presentation only. Never becomes part of a Companion envelope. */
export function DemoFocus({ surface, entityId, children, fill = false }: DemoFocusTarget & { children: ReactNode; fill?: boolean }) {
  const target = useContext(DemoFocusContext);
  const active = target?.surface === surface && target.entityId === entityId;
  const ref = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    if (!active || !ref.current) return;
    const element = ref.current;
    // Wait for the panel and message layout, then scroll only its owner.
    // This never advances playback or moves keyboard focus.
    const frame = requestAnimationFrame(() => {
      for (let parent = element.parentElement; parent; parent = parent.parentElement) {
        if (!/(auto|scroll)/.test(getComputedStyle(parent).overflowY)) continue;
        const box = element.getBoundingClientRect();
        const bounds = parent.getBoundingClientRect();
        // Keep the preceding question with a reactive answer when both fit.
        const previous = surface === "reactive" ? element.previousElementSibling?.getBoundingClientRect() : undefined;
        const top = previous && box.bottom - previous.top <= bounds.height ? previous.top : box.top;
        if (top < bounds.top) parent.scrollTop += top - bounds.top;
        else if (box.bottom > bounds.bottom) parent.scrollTop += Math.min(top - bounds.top, box.bottom - bounds.bottom);
        break;
      }
    });
    return () => cancelAnimationFrame(frame);
  }, [active, target, surface]);
  if (!active) return <>{children}</>;
  return (
    <div ref={ref} aria-current="step" data-demo-current={surface} data-demo-entity={entityId} className={cn("rounded-lg ring-2 ring-primary ring-inset", fill && "h-full min-h-0")}>
      {children}
    </div>
  );
}
