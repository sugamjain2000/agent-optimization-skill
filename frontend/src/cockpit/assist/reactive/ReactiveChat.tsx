// The agent-initiated view: chat with the companion on the stock
// assistant-ui thread (markdown answers, citations), with the reactive
// composer (voice input, no attachments) and the simulator-style
// centered welcome in the additive slots.
import { AssistantRuntimeProvider } from "@assistant-ui/react";

import { Thread } from "@/baseline/components/assistant-ui/thread";

import type { CompanionClientState } from "../../../state/companionState";
import { AnswerProvenanceFooter } from "./AnswerProvenance";
import { ReactiveComposer } from "./ReactiveComposer";
import { ReactiveWelcome } from "./ReactiveWelcome";
import { useCompanionChatRuntime } from "./useCompanionChatRuntime";
import { recordedChatComponents } from "./RecordedReactiveChat";

const COMPONENTS = {
  Composer: ReactiveComposer,
  Welcome: ReactiveWelcome,
  MessageTail: AnswerProvenanceFooter,
  dockComposer: true,
};


export function ReactiveChat({
  assist,
  onAsk,
  readOnly = false,
}: {
  assist: CompanionClientState;
  onAsk?: ((question: string) => void) | undefined;
  readOnly?: boolean | undefined;
}) {
  const runtime = useCompanionChatRuntime(assist, readOnly ? undefined : onAsk);
  return (
    <AssistantRuntimeProvider runtime={runtime}>
      <div className="h-full [&_.aui-thread-root]:h-full">
        <Thread autoFocus={false} components={readOnly ? recordedChatComponents : COMPONENTS} />
      </div>
    </AssistantRuntimeProvider>
  );
}
