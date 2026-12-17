/** State-fed chat binding; safe for hosts that do not own a live client. */
import { type AssistantRuntime, type ThreadMessageLike, useExternalStoreRuntime } from '@assistant-ui/react';
import type { CompanionClientState, ReactiveMessage } from '../core/types.js';
import { convertReactiveMessageToThreadMessageLike } from './stream-adapter.js';

export interface CompanionChatRuntimeOptions {
  /** Retain host-owned provenance, formatting, and message presentation policy. */
  convertMessage?: (message: ReactiveMessage) => ThreadMessageLike;
}

export function useCompanionChatRuntime(
  state: CompanionClientState,
  onAsk?: (question: string) => void | Promise<void>,
  options: CompanionChatRuntimeOptions = {},
): AssistantRuntime {
  return useExternalStoreRuntime({
    messages: state.reactiveThread,
    isRunning: state.isGenerating,
    convertMessage: options.convertMessage ?? convertReactiveMessageToThreadMessageLike,
    onNew: async message => {
      const text = message.content
        .filter(part => part.type === 'text')
        .map(part => part.text)
        .join('\n');
      if (text.trim() && onAsk) await onAsk(text.trim());
    },
  });
}
