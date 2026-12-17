import { useState } from "react";
import { ChevronLeft, ChevronRight, SkipForward } from "lucide-react";
import {
  type CompanionEnvelopeV1,
  type SuggestionFeedbackRating,
  type SuggestionFeedbackReason,
} from "@gecx/companion-kit/replay";
import { foldGuidanceFeed } from "./foldGuidanceFeed";
import { Button } from "@/baseline/components/ui/button";
import { selectToolHistory, type CompanionClientState } from "../../../state/companionState";
import { DemoFocus, DemoFocusContext } from "@/demo-mode/DemoFocus";
import { GuidanceCard } from "./GuidanceCard";
import { WorkflowCard } from "./WorkflowCard";
import { GateCard } from "./GateCard";
import { SmartReplies } from "./SmartReplies";
import { StatusNotice } from "./StatusNotice";
import { ToolHistory } from "../reactive/ToolHistory";

export interface FeedActions {
  /** Guidance suggested-reply adoption. Smart-reply replyIds are not a
   * supported feedback surface and remain visibly disabled. */
  onUseReply?: ((suggestionId: string | undefined, text: string) => void) | undefined;
  onFeedback?: ((
    suggestionId: string,
    rating: SuggestionFeedbackRating,
    reasonCode?: SuggestionFeedbackReason,
  ) => void) | undefined;
  onComment?: ((suggestionId: string, editedText: string) => void) | undefined;
  onDecideGate?: ((gateId: string, approved: boolean, edits?: Record<string, string>) => void | Promise<void>) | undefined;
  canDecideGate?: ((gateId: string) => boolean) | undefined;
  onCaptureVariable?: ((stepId: string, key: string, value: string) => void) | undefined;
  onStartWorkflow?: ((workflowId: string) => void) | undefined;
  onCompleteStep?: (
    (workflowId: string, stepId: string, variables?: Record<string, string>) => void
  ) | undefined;
  onRevertStep?: ((workflowId: string, stepId: string) => void) | undefined;
  onEditVariables?: (
    (workflowId: string, stepId: string, variables: Record<string, string>) => void
  ) | undefined;
  onExitWorkflow?: ((workflowId: string) => void) | undefined;
}

/** Current guidance and its supporting content, shared by every React host. */
export function ProactiveFeed({ assist, actions = {}, allowGateRejection = true, events = [], selectionKey = assist.conversationId ?? "" }: {
  assist: CompanionClientState;
  actions?: FeedActions | undefined;
  allowGateRejection?: boolean;
  events?: readonly CompanionEnvelopeV1[];
  selectionKey?: string | number;
}) {
  const details = (target: "guidance" | "workflow" | "sources" | "tool", title: string, body: React.ReactNode) => <details data-presentation-expand={target} className="rounded-lg border bg-card"><summary className="cursor-pointer px-3 py-2 text-sm font-medium">{title}</summary><div className="p-2">{body}</div></details>;
  // Guidance belongs to the workflow step active when its event arrived.
  // A later step must not inherit an instruction from the previous step.
  const guidanceSteps = new Map<string, string>();
  let stepKey: string | undefined;
  for (const event of events) {
    const payload = event.payload;
    if (payload.type === "workflow_state") stepKey = `${payload.workflow.workflowId}:${payload.workflow.activeStepId}`;
    if (payload.type === "proactive_guidance" && stepKey) guidanceSteps.set(payload.guidanceId, stepKey);
  }
  const scopedGuidances = assist.workflow && events.length
    ? assist.guidances.filter(guidance => guidanceSteps.get(guidance.id) === `${assist.workflow!.workflowId}:${assist.workflow!.activeStepId}`)
    : assist.guidances;
  const folded = foldGuidanceFeed(scopedGuidances, assist.toolExecutions);
  const guidances = folded.map(item => item.guidance);
  const [selection, setSelection] = useState<{ key: string | number; id: string | null }>({ key: selectionKey, id: null });
  const selectedIndex = selection.key === selectionKey && selection.id ? Math.max(0, guidances.findIndex(item => item.id === selection.id)) : 0;
  const currentGuidance = guidances[selectedIndex];
  const choose = (index: number) => setSelection({ key: selectionKey, id: index === 0 ? null : guidances[index]?.id ?? null });
  const pendingGates = Object.values(assist.pendingGates);
  const isLatest = selectedIndex === 0;
  const suggestedWorkflows = currentGuidance?.suggestedWorkflows ?? assist.workflow?.suggestedWorkflows;
  const supportingContext = currentGuidance?.instructionSource || currentGuidance?.suggestedQuestions?.length || assist.toolExecutions.length ? <details data-supporting-context className="border-t pt-3">
    <summary className="cursor-pointer text-xs font-medium text-muted-foreground">Supporting context</summary>
    <div className="mt-2 space-y-2">
      {currentGuidance?.instructionSource || currentGuidance?.suggestedQuestions?.length ? details("guidance", "Guidance details", <GuidanceCard guidance={{ id: currentGuidance.id, title: currentGuidance.title, instructionSource: currentGuidance.instructionSource, suggestedQuestions: currentGuidance.suggestedQuestions, toolExecutions: currentGuidance.toolExecutions }} />) : null}
      {assist.toolExecutions.length ? details("tool", "Tool history", <DemoFocusContext.Provider value={null}><ToolHistory entries={selectToolHistory(assist)} /></DemoFocusContext.Provider>) : null}
    </div>
  </details> : null;
  const guidanceContent = currentGuidance ? <DemoFocus surface="guidance" entityId={currentGuidance.id}><GuidanceCard guidance={currentGuidance} presentation embedded={!!assist.workflow} updateCount={folded[selectedIndex]?.updateCount}
    onUseReply={actions.onUseReply ? text => actions.onUseReply?.(currentGuidance.id, text) : undefined}
    onFeedback={actions.onFeedback ? (rating, reason) => actions.onFeedback?.(currentGuidance.id, rating, reason) : undefined}
    onComment={actions.onComment ? text => actions.onComment?.(currentGuidance.id, text) : undefined}>
              {isLatest ? <>
                <DemoFocus surface="notices">{(assist.statuses ?? []).map((status, index) => <StatusNotice key={index} status={status} />)}</DemoFocus>
                {assist.smartReplies?.length ? <DemoFocus surface="replies"><SmartReplies replies={assist.smartReplies} /></DemoFocus> : null}
                {pendingGates.map(gate => <DemoFocus key={gate.gateId} surface="gate" entityId={gate.gateId}><div data-replay-gate={gate.executionId}><GateCard embedded gate={gate} allowReject={allowGateRejection} onDecide={!actions.canDecideGate || actions.canDecideGate(gate.gateId) ? actions.onDecideGate : undefined} /></div></DemoFocus>)}
                {supportingContext}
              </> : null}
            </GuidanceCard></DemoFocus> : <>
              <DemoFocus surface="notices">{(assist.statuses ?? []).map((status, index) => <StatusNotice key={index} status={status} />)}</DemoFocus>
              {assist.smartReplies?.length ? <DemoFocus surface="replies"><SmartReplies replies={assist.smartReplies} /></DemoFocus> : null}
              {pendingGates.map(gate => <DemoFocus key={gate.gateId} surface="gate" entityId={gate.gateId}><div data-replay-gate={gate.executionId}><GateCard gate={gate} allowReject={allowGateRejection} onDecide={!actions.canDecideGate || actions.canDecideGate(gate.gateId) ? actions.onDecideGate : undefined} /></div></DemoFocus>)}
              {assist.workflow ? <p className="text-sm text-muted-foreground">{assist.workflow.steps.find(step => step.stepId === assist.workflow!.activeStepId)?.description}</p> : assist.toolExecutions.length ? supportingContext : <p className="p-3 text-sm text-muted-foreground">No guidance yet</p>}
            </>;
  const navigation = guidances.length > 1 ? <nav aria-label="Guidance history" className="flex items-center justify-end gap-1">
    <span className="mr-auto text-xs text-muted-foreground">{isLatest ? "Current guidance" : "Earlier guidance"}</span>
    <Button variant="ghost" size="icon-sm" aria-label="Earlier guidance" disabled={selectedIndex >= guidances.length - 1} onClick={() => choose(selectedIndex + 1)}><ChevronLeft /></Button>
    <Button variant="ghost" size="icon-sm" aria-label="Newer guidance" disabled={isLatest} onClick={() => choose(selectedIndex - 1)}><ChevronRight /></Button>
    <Button variant="ghost" size="icon-sm" aria-label="Return to current" disabled={isLatest} onClick={() => choose(0)}><SkipForward /></Button>
  </nav> : null;
  return <div data-presentation-scroll="proactive" className="flex h-full min-h-0 flex-col gap-2.5 overflow-y-auto bg-muted p-3">
    {navigation}
    {!assist.workflow && suggestedWorkflows?.length ? (
      <WorkflowCard
        suggestedWorkflows={suggestedWorkflows}
        onStartWorkflow={actions.onStartWorkflow}
      />
    ) : null}
    {assist.workflow ? (
      <DemoFocus surface="workflow" entityId={assist.workflow.workflowId}>
        <WorkflowCard
          workflow={assist.workflow}
          suggestedWorkflows={suggestedWorkflows}
          presentation
          onCaptureVariable={actions.onCaptureVariable}
          onUseReply={actions.onUseReply}
          onStartWorkflow={actions.onStartWorkflow}
          onCompleteStep={actions.onCompleteStep}
          onRevertStep={actions.onRevertStep}
          onEditVariables={actions.onEditVariables}
          onExitWorkflow={actions.onExitWorkflow}
        >
          {guidanceContent}
        </WorkflowCard>
      </DemoFocus>
    ) : (
      guidanceContent
    )}
  </div>;
}
