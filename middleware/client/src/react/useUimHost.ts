import { useEffect, useRef, useState } from 'react';
import { mountUim, type UimHost, type UimHostOptions } from '../uim/host.js';

export interface UseUimHostOptions extends Omit<UimHostOptions,
  'conversationName' | 'conversationProfileName' | 'notifierToken'> {
  /** Bound conversation. While absent the module mounts on the standby
   *  conversation, display-only, until a call binds. */
  conversationName?: string | undefined;
  /** Reserved placeholder returned by POST /api/v1/uim/notifier-token. */
  standbyConversationName?: string | undefined;
  conversationProfileName?: string | undefined;
  notifierToken?: string | undefined;
}

/** Optional React lifecycle adapter. The app supplies layout and status chrome. */
export function useUimHost(options: UseUimHostOptions) {
  const root = useRef<HTMLDivElement>(null);
  const host = useRef<UimHost | null>(null);
  const latest = useRef(options);
  latest.current = options;
  const [status, setStatus] = useState<'loading' | 'ready' | 'failed'>('loading');
  const [themeError, setThemeError] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const { conversationName, standbyConversationName, conversationProfileName, channel = 'chat',
    hideGuidanceSubtitle, background } = options;
  const boundName = conversationName ?? standbyConversationName;
  const mountable = Boolean(conversationProfileName && options.notifierToken);

  useEffect(() => {
    if (!root.current || !mountable) return;
    const current = latest.current;
    try {
      host.current = mountUim(root.current, {
        ...current,
        channel,
        conversationName: boundName,
        conversationProfileName: current.conversationProfileName!,
        notifierToken: current.notifierToken!,
        onThemeError: (message) => { setThemeError(message); latest.current.onThemeError?.(message); },
        onStatus: (next, message) => {
          setStatus(next); setError(message); current.onStatus?.(next, message);
        },
      });
    } catch (cause) {
      setStatus('failed');
      setError(cause instanceof Error ? cause.message : 'Unable to mount Agent Assist');
    }
    return () => { host.current?.dispose(); host.current = null; };
    // notifierToken, channel, and binding changes flow through update(): the host
    // keeps the connector, its socket, and the mounted element.
  }, [mountable, conversationProfileName,
    hideGuidanceSubtitle, background]);

  useEffect(() => {
    host.current?.update({
      theme: options.theme,
      onThemeChange: options.onThemeChange,
      onThemeError: options.onThemeError,
      interactive: options.interactive,
      notifierToken: options.notifierToken,
      channel,
      onSuggestedMessageSelected: options.onSuggestedMessageSelected,
      conversationName: boundName,
      summaryRequest: options.summaryRequest,
      assistantCollapsed: options.assistantCollapsed,
    });
  }, [options.theme, options.onThemeChange, options.onThemeError, options.interactive,
    options.notifierToken, channel, options.onSuggestedMessageSelected, boundName, options.summaryRequest,
    options.assistantCollapsed]);

  return { ref: root, status, error, themeError };
}
