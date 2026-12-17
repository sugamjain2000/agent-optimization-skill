import { initUimConnector, type UimConnector } from './connector.js';
import { synchronizeUimTheme, type UimTheme } from './theme.js';
import { uimHostStyles } from './styles.js';
import { synchronizeUimSummary, type UimSummaryRequest } from './summary.js';
export type { UimSummaryRequest } from './summary.js';

export interface UimHostUpdate {
  theme?: UimTheme | undefined;
  onThemeChange?: ((theme: UimTheme) => void) | undefined;
  onThemeError?: ((message: string | null) => void) | undefined;
  /** Keep presentation mounted while the application acquires interaction authority. */
  interactive?: boolean | undefined;
  /** Rotated session token; forwarded to the connector for REST and socket. */
  notifierToken?: string | undefined;
  /** Presentation channel on <agent-assist-companion-agent>; 'chat' shows the Copy action on suggested replies. */
  channel?: 'chat' | 'voice' | undefined;
  /** Invoked when the operator clicks Copy/Use on a suggested reply or workflow message inside UIM. */
  onSuggestedMessageSelected?: ((message: string) => void) | undefined;
  /** Conversation the connector subscribes to — the session's bound
   *  conversation, or the reserved standby placeholder while no call is
   *  bound. Changes join the new room and dispatch
   *  `active-conversation-selected`; the element and connector both persist. */
  conversationName?: string | undefined;
  /** A ready result the managed summary panel should request and display. */
  summaryRequest?: UimSummaryRequest | undefined;
  /** Start "Your assistant" folded so the next-best-action card has the height; its header or the
   *  resize handle opens it. Applied again only when the value changes. */
  assistantCollapsed?: boolean | undefined;
}
export interface UimHostOptions extends UimHostUpdate {
  conversationProfileName: string;
  /** Portal session marker minted by POST /api/v1/uim/notifier-token. */
  notifierToken: string;
  channel?: 'chat' | 'voice' | undefined;
  bundleChannel?: 'pinned' | 'staging' | undefined;
  /** Keep Google-native controls; these options only change presentation. */
  hideGuidanceSubtitle?: boolean | undefined;
  background?: string | undefined;
  /** Passed through to the connector for its own event dispatch options. */
  uiModuleEventOptions?: Record<string, unknown> | undefined;
  onStatus?: ((status: 'loading' | 'ready' | 'failed', error: string | null) => void) | undefined;
}
export interface UimHost {
  readonly ready: Promise<void>;
  /** Resolves when the latest requested conversation attach has finished —
   *  element mounted (or subscribe failed). Await after
   *  `update({conversationName})` before depending on the new room. */
  readonly settled: Promise<void>;
  update(patch: UimHostUpdate): void;
  dispose(): void;
}

// Google's v1 event bus is page-global. Refuse a second host rather than
// letting two widgets consume each other's connector events. A disposed
// connector is neutered synchronously (see connector.dispose), so a new host
// mounted right after a dispose cannot be driven by the stale one.
let activeHost: HTMLElement | undefined;

export function mountUim(root: HTMLElement, options: UimHostOptions): UimHost {
  if (activeHost)
    throw new Error('Only one Google UIM host can be mounted per page. Dispose the previous host first.');
  activeHost = root;
  let disposed = false;
  let loaded = false;
  let current = { ...options };
  let connector: UimConnector | undefined;
  let summary: ReturnType<typeof synchronizeUimSummary> | undefined;
  const cleanups: Array<() => void> = [];
  const previousBackground = root.style.getPropertyValue('--companion-uim-background');
  root.dataset.companionUimHost = '';
  root.toggleAttribute('inert', !loaded || current.interactive === false);
  root.toggleAttribute('data-hide-guidance-subtitle', options.hideGuidanceSubtitle ?? true);
  root.style.setProperty('--companion-uim-background', options.background ?? 'transparent');
  const style = document.createElement('style');
  style.textContent = uimHostStyles;
  root.append(style);
  root.toggleAttribute('data-assistant-collapsed', options.assistantCollapsed === true);
  const openAssistant = (event: Event) => {
    const target = event.target as Element | null;
    if (target?.closest?.('.reactive-header, .resize-handle')) root.removeAttribute('data-assistant-collapsed');
  };
  root.addEventListener('click', openAssistant, true);
  root.addEventListener('mousedown', openAssistant, true);
  cleanups.push(() => {
    root.removeEventListener('click', openAssistant, true);
    root.removeEventListener('mousedown', openAssistant, true);
    root.removeAttribute('data-assistant-collapsed');
  });
  const report = (status: 'loading' | 'ready' | 'failed', error: string | null = null) => {
    if (!disposed) options.onStatus?.(status, error);
  };
  const theme = synchronizeUimTheme(
    root,
    value => current.onThemeChange?.(value),
    message => current.onThemeError?.(message)
  );
  cleanups.push(() => theme.dispose());

  const makeElement = () => {
    const el = document.createElement('agent-assist-companion-agent');
    el.setAttribute('channel', current.channel ?? 'chat');
    // "Your assistant" asks with a unary `:analyzeContent`; the answer arrives by Pub/Sub.
    el.setAttribute('reactive-api', 'ANALYZE_CONTENT');
    return el;
  };
  let element = makeElement();

  // Listen for `suggested-message-selected` from the element and UIM event bus
  const seenEvents = new WeakSet<Event>();
  const handleSuggestedMessage = (event: Event) => {
    if (disposed || seenEvents.has(event)) return;
    seenEvents.add(event);
    const customEvent = event as CustomEvent<Record<string, unknown> | string | undefined>;
    const detail = customEvent.detail;
    const rawText =
      typeof detail === 'string'
        ? detail
        : (detail?.suggestedMessage ?? detail?.message ?? detail?.text);
    if (typeof rawText === 'string' && rawText.trim().length > 0) {
      current.onSuggestedMessageSelected?.(rawText);
    }
  };

  element.addEventListener('suggested-message-selected', handleSuggestedMessage);
  cleanups.push(() => element.removeEventListener('suggested-message-selected', handleSuggestedMessage));

  const wBus = window as unknown as {
    addAgentAssistEventListener?: (event: string, listener: EventListener) => void;
    removeAgentAssistEventListener?: (event: string, listener: EventListener) => void;
    _uiModuleEventTarget?: EventTarget;
  };
  if (typeof wBus.addAgentAssistEventListener === 'function') {
    wBus.addAgentAssistEventListener('suggested-message-selected', handleSuggestedMessage);
    cleanups.push(() => wBus.removeAgentAssistEventListener?.('suggested-message-selected', handleSuggestedMessage));
  }
  const initialBusTarget = wBus._uiModuleEventTarget;
  if (initialBusTarget) {
    initialBusTarget.addEventListener('suggested-message-selected', handleSuggestedMessage);
    cleanups.push(() => initialBusTarget.removeEventListener('suggested-message-selected', handleSuggestedMessage));
  }

  /** Integrator contract: nobody inside Google's bundles dispatches
   *  `active-conversation-selected`; the host must. The connector uses it to
   *  repoint which conversation's participants serve tool actions, and the
   *  module store sets `activeConversationName` from it. The module's
   *  listener registers during Angular bootstrap — after append — so the
   *  event is re-dispatched on a short, bounded schedule. It is idempotent:
   *  the connector ignores repeats for already-initialized conversations. */
  const dispatchActiveConversation = (name: string) => {
    const w = window as unknown as {
      dispatchAgentAssistEvent?: (event: string, detail: {detail: unknown}) => void;
      _uiModuleEventTarget?: EventTarget;
    };
    if (w.dispatchAgentAssistEvent) {
      w.dispatchAgentAssistEvent('active-conversation-selected', {detail: {conversationName: name}});
    } else {
      // The bundle lazily creates its own detached-div target, not document.
      w._uiModuleEventTarget?.dispatchEvent(
        new CustomEvent('active-conversation-selected', {detail: {conversationName: name}}));
    }
  };
  let desiredName: string | undefined;
  // attachedName records the conversation that fully landed — subscribe
  // resolved, element mounted, selection dispatched — not just requested.
  let attachedName: string | undefined;
  // At most one attach runs per name; concurrent callers share its promise
  // instead of subscribing twice.
  let pendingAttach: { name: string | undefined; promise: Promise<void> } | undefined;
  let currentAttach: Promise<void> = Promise.resolve();

  /** Point connector and element at a new notifier room. Both persist — the
   *  connector keeps its socket, the element stays mounted; conversation
   *  changes are signalled the way Google's integrator contract intends:
   *  join the room, then dispatch `active-conversation-selected`. The module
   *  swaps which conversation's state it renders on that event, so remounting
   *  the element (which loses the store's initialized conversations and
   *  re-races the init pipeline) is neither needed nor wanted. */
  const attach = (name: string | undefined): Promise<void> => {
    desiredName = name;
    if (pendingAttach && pendingAttach.name === name) return pendingAttach.promise;
    if (attachedName === name && (name === undefined || element.isConnected))
      return Promise.resolve();
    const promise = run(name);
    pendingAttach = { name, promise };
    void promise.finally(() => {
      if (pendingAttach?.promise === promise) pendingAttach = undefined;
    });
    return promise;
  };

  const run = (name: string | undefined): Promise<void> => (async () => {
    // Supersede is judged by the requested name: concurrent attach calls for
    // the same conversation must not invalidate each other mid-flight.
    if (disposed || desiredName !== name) return;
    if (attachedName === name) return;
    // Before connector init resolves there is nothing to subscribe through;
    // the ready flow attaches desiredName once the socket exists. Re-enter
    // run() directly — attach() would return this attach's own promise and
    // deadlock.
    if (!connector) {
      return ready.catch(() => undefined).then(() => run(desiredName));
    }
    if (attachedName) connector.unsubscribe(attachedName);
    if (!name) {
      attachedName = undefined;
      summary?.update(undefined, undefined);
      return;
    }
    try {
      await connector.subscribe(name);
    } catch {
      return; // subscribe reports through onError/report already
    }
    if (disposed || desiredName !== name) return;
    attachedName = name;
    if (!element.isConnected) root.append(element);
    // Element is mounted first so its bus listeners attach as bootstrap ticks;
    // dispatch marks the room active and kicks off the REST bootstrap.
    dispatchActiveConversation(name);
    if (current.summaryRequest) root.removeAttribute('data-assistant-collapsed');
    summary?.update(name, current.summaryRequest);
    // The module's store subscribes during bootstrap; re-dispatch until it
    // has had a chance to register. Repeats are no-ops for the connector.
    for (const delay of [80, 250, 600]) {
      setTimeout(() => {
        if (!disposed && desiredName === name && element.isConnected) {
          if (!root.hasAttribute('data-uim-theme-syncing'))
            dispatchActiveConversation(name);
          if (delay === 600 && loaded) theme.update(current.theme);
        }
      }, delay);
    }
  })();

  const update = (patch: UimHostUpdate) => {
    if (disposed) return;
    const nameChanged = 'conversationName' in patch && patch.conversationName !== desiredName;
    const channelChanged = 'channel' in patch && patch.channel !== undefined && patch.channel !== current.channel;
    const collapseChanged = 'assistantCollapsed' in patch && patch.assistantCollapsed !== current.assistantCollapsed;
    current = { ...current, ...patch, notifierToken: patch.notifierToken ?? current.notifierToken };
    if (collapseChanged) root.toggleAttribute('data-assistant-collapsed', current.assistantCollapsed === true);
    if (current.summaryRequest) root.removeAttribute('data-assistant-collapsed');
    if (channelChanged && current.channel) {
      element.setAttribute('channel', current.channel);
    }
    root.toggleAttribute('inert', !loaded || current.interactive === false);
    if (patch.notifierToken) connector?.setAuthToken(patch.notifierToken);
    summary?.update(current.conversationName, current.summaryRequest);
    if (nameChanged) currentAttach = attach(current.conversationName);
    if (loaded) theme.update(current.theme);
  };
  report('loading');
  const initTimer = setTimeout(() => {
    if (!loaded) {
      report('failed', 'Agent Assist did not finish initializing within 20s');
    }
  }, 20_000);
  cleanups.push(() => clearTimeout(initTimer));
  const ready = (async () => {
    if (disposed) return;
    connector = initUimConnector({
      conversationProfileName: options.conversationProfileName,
      authToken: options.notifierToken,
      channel: options.channel,
      bundleChannel: options.bundleChannel,
      uiModuleEventOptions: options.uiModuleEventOptions,
      onError: (message) => report('failed', message),
    });
    await connector.ready;
    if (disposed) return;
    const lateBusTarget = wBus._uiModuleEventTarget;
    if (lateBusTarget && lateBusTarget !== initialBusTarget) {
      lateBusTarget.addEventListener('suggested-message-selected', handleSuggestedMessage);
      cleanups.push(() => lateBusTarget.removeEventListener('suggested-message-selected', handleSuggestedMessage));
    }
    summary = synchronizeUimSummary(window as unknown as Parameters<typeof synchronizeUimSummary>[0]);
    cleanups.push(() => summary?.dispose());
    currentAttach = attach(desiredName ?? current.conversationName);
    await currentAttach;
    loaded = true;
    root.toggleAttribute('inert', current.interactive === false);
    report('ready');
    theme.update(current.theme);
  })().catch((error: unknown) => {
    report('failed', error instanceof Error ? error.message : 'Unable to initialize Agent Assist UI module');
    throw error;
  });
  void ready.catch(() => undefined);
  return {
    ready,
    get settled() {
      return currentAttach;
    },
    update,
    dispose() {
      if (disposed) return;
      disposed = true;
      cleanups.reverse().forEach(cleanup => cleanup());
      connector?.dispose();
      connector = undefined;
      element.remove();
      style.remove();
      delete root.dataset.companionUimHost;
      root.removeAttribute('data-hide-guidance-subtitle');
      root.removeAttribute('inert');
      if (previousBackground) root.style.setProperty('--companion-uim-background', previousBackground);
      else root.style.removeProperty('--companion-uim-background');
      activeHost = undefined;
    },
  };
}
