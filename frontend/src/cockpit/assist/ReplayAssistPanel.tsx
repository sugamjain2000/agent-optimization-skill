import type { CompanionClientState } from "@/state/companionState";
import { AssistPanelView } from "./AssistPanelView";
import { RecordedReactiveChat, type RecordedWelcome } from "./reactive/RecordedReactiveChat";

interface ReplayAssistPanelProps {
  assist: CompanionClientState;
  /** The player validates the current pending execution before advancing. */
  onApprove?: ((executionId: string) => void) | undefined;
  approvableExecutionIds?: readonly string[] | undefined;
  welcome?: RecordedWelcome | undefined;
}

export function ReplayAssistPanel({ assist, onApprove, approvableExecutionIds = [], welcome }: ReplayAssistPanelProps) {
  const eligible = (gateId: string) => Object.values(assist.pendingGates).some(gate => gate.gateId === gateId && gate.status === "PENDING" && approvableExecutionIds.includes(gate.executionId));
  return <AssistPanelView
    assist={assist}
    readOnly
    feedActions={onApprove ? { canDecideGate: eligible, onDecideGate: (gateId, approved) => {
      const gate = Object.values(assist.pendingGates).find(item => item.gateId === gateId);
      if (approved && gate && eligible(gateId)) onApprove(gate.executionId);
    } } : undefined}
    reactiveChat={<RecordedReactiveChat assist={assist} welcome={welcome} />}
  />;
}
