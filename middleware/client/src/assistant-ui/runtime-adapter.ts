/**
 * @gecx/companion-kit/assistant-ui Runtime Adapter
 * 
 * Official assistant-ui useExternalStoreRuntime binding for Google Customer
 * Engagement Suite (CES) & Dialogflow Companion Agents.
 */

import type { AssistantRuntime } from '@assistant-ui/react';
import { useCallback, useSyncExternalStore } from 'react';
import type { HeadlessCompanionClient } from '../core/client.js';
import { useCompanionChatRuntime } from './state.js';
export { useCompanionChatRuntime, type CompanionChatRuntimeOptions } from './state.js';

/**
 * Convenience hook binding directly to a HeadlessCompanionClient instance.
 */
export function useClientCompanionChatRuntime(
  client: HeadlessCompanionClient
): AssistantRuntime {
  const subscribe = useCallback((onChange: () => void) => client.subscribe(onChange), [client]);
  const snapshot = useCallback(() => client.state, [client]);
  const state = useSyncExternalStore(subscribe, snapshot, snapshot);
  return useCompanionChatRuntime(state, q => client.ask(q));
}
