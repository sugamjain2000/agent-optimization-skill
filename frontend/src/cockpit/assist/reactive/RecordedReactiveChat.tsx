// Recorded chat has no CompanionProvider, speech hook, or command adapter.
import { AssistantRuntimeProvider, useAuiState } from "@assistant-ui/react";
import { useMemo, type PropsWithChildren } from "react";

import { Thread } from "@/baseline/components/assistant-ui/thread";
import { ReactiveComposerView } from "./ReactiveComposerView";
import { ReactiveWelcomeView } from "./ReactiveWelcomeView";
import { DemoFocus } from "@/demo-mode/DemoFocus";
import type { CompanionClientState } from "@/state/companionState";
import { AnswerProvenanceFooter } from "./AnswerProvenance";
import { useCompanionChatRuntime } from "./useCompanionChatRuntime";

export interface RecordedWelcome {
  title: string;
  description: string;
}

function RecordedMessageFrame({ children }: PropsWithChildren) {
  const id = useAuiState(state => state.message.id);
  return <DemoFocus surface="reactive" entityId={id}>{children}</DemoFocus>;
}

function RecordedComposer() { return <ReactiveComposerView readOnly />; }
function RecordedWelcomeView({ title, description }: { title?: string | undefined; description?: string | undefined }) {
  return <ReactiveWelcomeView title={title} description={description} examplePrompts={[]} />;
}

export const recordedChatComponents = {
  Composer: RecordedComposer,
  Welcome: RecordedWelcomeView,
  MessageFrame: RecordedMessageFrame,
  MessageTail: AnswerProvenanceFooter,
  readOnly: true,
  dockComposer: true,
};

interface RecordedReactiveChatProps {
  assist: CompanionClientState;
  welcome?: RecordedWelcome | undefined;
}

export function RecordedReactiveChat({ assist, welcome }: RecordedReactiveChatProps) {
  const runtime = useCompanionChatRuntime(assist);
  const title = welcome?.title;
  const description = welcome?.description;
  const components = useMemo(() => ({ ...recordedChatComponents,
    Welcome: () => <RecordedWelcomeView title={title} description={description} />,
  }), [title, description]);
  return <AssistantRuntimeProvider runtime={runtime}>
    <div className="h-full [&_.aui-thread-root]:h-full"><Thread autoFocus={false} components={components} /></div>
  </AssistantRuntimeProvider>;
}
