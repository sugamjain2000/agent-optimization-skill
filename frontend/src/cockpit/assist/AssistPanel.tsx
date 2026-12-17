// Live composition retains package prompts and the speech-enabled composer.
import type { CompanionClientState } from "../../state/companionState";
import { AssistPanelView } from "./AssistPanelView";
import type { FeedActions } from "./proactive/ProactiveFeed";
import { ReactiveChat } from "./reactive/ReactiveChat";

interface AssistPanelProps {
  assist: CompanionClientState;
  onAsk?: ((question: string) => void) | undefined;
  feedActions?: FeedActions | undefined;
  onGenerateSummary?: (() => void) | undefined;
  readOnly?: boolean | undefined;
  callStage?: string | undefined;
  selectionKey?: string | number;
}

export function AssistPanel({ onAsk, ...props }: AssistPanelProps) {
  return <AssistPanelView {...props} reactiveChat={<ReactiveChat assist={props.assist} onAsk={onAsk} readOnly={props.readOnly} />} />;
}
