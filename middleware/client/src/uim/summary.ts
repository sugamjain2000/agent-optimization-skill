/** Ask the managed panel for a ready result once its conversation has initialized. */
export interface UimSummaryRequest {
  /** Stable result identity; repeated application snapshots do not request it again. */
  key: string;
  request?: { latestMessage?: string; contextSize?: number } | undefined;
}

interface ModuleWindow {
  _uiModuleEventTarget?: EventTarget;
  dispatchAgentAssistEvent?: (name: string, event: { detail: unknown }) => void;
}

export function synchronizeUimSummary(moduleWindow: ModuleWindow) {
  const target = moduleWindow._uiModuleEventTarget;
  const initialized = new Set<string>();
  const pending = new Set<string>();
  const sent = new Set<string>();
  let conversation: string | undefined;
  let summary: UimSummaryRequest | undefined;
  let disposed = false;
  const listeners: Array<[string, EventListener]> = [];

  const flush = () => {
    if (disposed || !conversation || !summary || !initialized.has(conversation)
      || pending.has(conversation) || sent.has(summary.key)) return;
    sent.add(summary.key);
    const detail = { conversationName: conversation, nonce: crypto.randomUUID(), request: summary.request ?? {} };
    if (moduleWindow.dispatchAgentAssistEvent) {
      moduleWindow.dispatchAgentAssistEvent('conversation-summarization-requested', { detail });
    } else {
      target?.dispatchEvent(new CustomEvent('conversation-summarization-requested', { detail }));
    }
  };
  // Initialization reaches the connector and Angular listeners on the same
  // bus. Dispatch after all of them have stored the conversation.
  const schedule = () => queueMicrotask(flush);
  const listen = (name: string, callback: (detail: Record<string, unknown>) => void) => {
    const listener: EventListener = event => callback((event as CustomEvent<Record<string, unknown>>).detail ?? {});
    target?.addEventListener(name, listener);
    listeners.push([name, listener]);
  };
  listen('conversation-initialized', detail => {
    const name = (detail.conversation as { name?: string } | undefined)?.name;
    if (name) initialized.add(name);
    schedule();
  });
  listen('conversation-summarization-requested', detail => {
    if (typeof detail.conversationName === 'string') pending.add(detail.conversationName);
  });
  listen('conversation-summarization-received', detail => {
    if (typeof detail.conversationName === 'string') pending.delete(detail.conversationName);
    const record = (detail.response as { summary?: { answerRecord?: string } } | undefined)?.summary?.answerRecord;
    if (record) sent.add(record);
    schedule();
  });
  listen('dialogflow-api-error', detail => {
    if (detail.source !== 'CONVERSATION_SUMMARIZATION') return;
    if (typeof detail.conversationName === 'string') pending.delete(detail.conversationName);
    schedule();
  });

  return {
    update(name: string | undefined, request: UimSummaryRequest | undefined) {
      conversation = name;
      summary = request;
      schedule();
    },
    dispose() {
      disposed = true;
      listeners.forEach(([name, listener]) => target?.removeEventListener(name, listener));
      initialized.clear(); pending.clear(); sent.clear();
      conversation = undefined; summary = undefined;
    },
  };
}
