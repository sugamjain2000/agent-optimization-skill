import { AlignLeft, Sparkles, Wrench } from "lucide-react";
import { useContext, useState, type ReactNode } from "react";
import type { CompanionEnvelopeV1 } from "@gecx/companion-kit/replay";
import { cn } from "@/baseline/lib/utils";
import { ResizableHandle, ResizablePanel, ResizablePanelGroup } from "@/baseline/components/ui/resizable";
import { selectToolHistory, type CompanionClientState } from "../../state/companionState";
import { PanelHeader, panelClass } from "../chrome/primitives";
import { ProactiveFeed, type FeedActions } from "./proactive/ProactiveFeed";
import { SentimentIndicator } from "./proactive/SentimentIndicator";
import { ToolHistory } from "./reactive/ToolHistory";
import { SummaryView } from "./SummaryView";
import { DemoFocus, DemoFocusContext, type DemoFocusTarget } from "@/demo-mode/DemoFocus";

type ReactiveView = "reactive" | "summary" | "tools";

/** The single React workspace layout. Hosts supply state, content and actions. */
export function AssistPanelView({ assist, reactiveChat, summaryView, feedActions, onGenerateSummary, readOnly = false, events = [], selectionKey = assist.conversationId ?? "", focusSurface, callStage }: {
  assist: CompanionClientState;
  reactiveChat: ReactNode;
  summaryView?: ReactNode | undefined;
  feedActions?: FeedActions | undefined;
  onGenerateSummary?: (() => void) | undefined;
  readOnly?: boolean | undefined;
  events?: readonly CompanionEnvelopeV1[] | undefined;
  selectionKey?: string | number | undefined;
  focusSurface?: DemoFocusTarget["surface"] | undefined;
  callStage?: string | undefined;
}) {
  const target = useContext(DemoFocusContext);
  const targetView: ReactiveView = target?.surface === "tools" ? "tools" : target?.surface === "summary" ? "summary" : "reactive";
  const [selection, setSelection] = useState({ target, key: selectionKey, view: targetView, seenTools: "[]", endHandled: false });
  const reset = selection.target !== target || selection.key !== selectionKey;
  // The ended stage forces Summary once per call; endHandled (carried in
  // selection, so a re-key re-arms it) lets a manual tab choice stick after.
  const endHandled = !reset && selection.endHandled;
  const forceSummary = callStage === "ended" && !endHandled;
  const tab = forceSummary ? "summary" : reset ? targetView : selection.view;
  const toolHistory = selectToolHistory(assist);
  const toolSignature = JSON.stringify(toolHistory);
  const seenTools = tab === "tools" ? toolSignature : reset ? "[]" : selection.seenTools;
  if (reset || seenTools !== selection.seenTools || (forceSummary && selection.view !== "summary")) {
    setSelection({ target, key: selectionKey, view: tab, seenTools, endHandled: endHandled || forceSummary });
  }
  const unseenTools = tab !== "tools" && toolHistory.length > 0 && toolSignature !== seenTools;
  return <ResizablePanelGroup direction="vertical">
    <ResizablePanel defaultSize={55} minSize={20}>
      <section aria-label="Proactive assistance" data-presentation-tab="proactive" data-demo-current={focusSurface && !["transcript", "reactive", "summary", "tools"].includes(focusSurface) ? focusSurface : undefined} className={cn(panelClass, "grid h-full grid-rows-[auto_minmax(0,1fr)]")}>
        <PanelHeader title="Agent Assist" right={assist.sentiment ? <DemoFocus surface="sentiment"><SentimentIndicator sentiment={assist.sentiment} /></DemoFocus> : null} />
        <div className="min-h-0"><ProactiveFeed assist={assist} events={events} selectionKey={selectionKey} actions={feedActions} allowGateRejection={!readOnly} /></div>
      </section>
    </ResizablePanel>
    <ResizableHandle withHandle className="bg-transparent data-[panel-group-direction=vertical]:h-2 [&>div]:h-3.5 [&>div]:w-8 [&>div]:rounded-full [&>div]:border [&>div]:bg-card [&>div]:shadow-(--elevation-raised)" />
    <ResizablePanel defaultSize={45} minSize={20}>
      <section aria-label="Reactive assistant" data-demo-current={focusSurface && ["reactive", "summary", "tools"].includes(focusSurface) ? focusSurface : undefined} className={cn(panelClass, "grid h-full grid-rows-[auto_minmax(0,1fr)]")}>
        <header className="flex items-center justify-center border-b bg-card px-3 py-1.5 text-xs font-medium text-muted-foreground">
          <div role="tablist" aria-label="Assistant sections" className="inline-flex rounded-full bg-muted p-0.5">
            {([["reactive", "Assistant", Sparkles], ["summary", "Summary", AlignLeft], ["tools", "Tool history", Wrench]] as const).map(([value, label, Icon]) => <button key={value} type="button" role="tab" data-presentation-tab={value} aria-selected={tab === value}
              onClick={() => setSelection({ target, key: selectionKey, view: value, seenTools: value === "tools" ? toolSignature : seenTools, endHandled: endHandled || forceSummary })}
              className={cn("relative flex items-center gap-1.5 rounded-full px-3 py-1", tab === value ? "bg-card font-medium text-primary shadow-(--elevation-raised)" : "hover:text-foreground")}>
              <Icon className="size-3.5" />{label}
              {value === "tools" && unseenTools ? <span aria-label="New tool activity" className="absolute -right-0.5 -top-0.5 size-2 rounded-full bg-primary" /> : null}
            </button>)}
          </div>
        </header>
        <div data-presentation-scroll="reactive" className="min-h-0">
          <div hidden={tab !== "reactive"} className="h-full">{reactiveChat}</div>
          <div hidden={tab !== "summary"} className="h-full"><DemoFocus surface="summary" fill>{summaryView ?? <SummaryView sections={assist.summary ?? null} onGenerate={onGenerateSummary} />}</DemoFocus></div>
          {tab === "tools" ? <ToolHistory entries={toolHistory} /> : null}
        </div>
      </section>
    </ResizablePanel>
  </ResizablePanelGroup>;
}
