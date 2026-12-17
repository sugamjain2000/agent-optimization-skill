/** Init/teardown of Google's UiModulesConnector for this pilot.

The connector owns request/response correlation, card history, tool approvals
and feedback. We only supply: the conversation profile, a session-bound
notifier token (used verbatim as the REST Authorization header and the socket
auth token), our Dialogflow proxy endpoint, and our Socket.IO notifier.
*/

import { loadUiModule } from './moduleRuntime.js';

export interface UiModulesConnectorInstance {
  init(config: Record<string, unknown>): Promise<void>;
  subscribeToEventBasedConversation(conversationName: string): void;
  unsubscribeFromEventBasedConversation(conversationName: string): void;
  setAuthToken(token: string): void;
  disconnect(): void;
}

declare global {
  interface Window {
    UiModulesConnector?: new () => UiModulesConnectorInstance;
  }
}

export interface UimConnectorOptions {
  conversationProfileName: string;
  /** Portal session marker minted by POST /api/v1/uim/notifier-token. */
  authToken: string;
  channel?: 'chat' | 'voice' | undefined;
  bundleChannel?: 'pinned' | 'staging' | undefined;
  /** Dialogflow REST proxy base; default '<origin>/api/v1/uim/df'. Must be
   * absolute — the client builds request URLs with `new URL(endpoint + path)`. */
  apiEndpoint?: string | undefined;
  /** Socket.IO notifier endpoint; default '<origin>/api/v1/uim'. */
  notifierEndpoint?: string | undefined;
  /** Passed through to the connector for its own event dispatch options. */
  uiModuleEventOptions?: Record<string, unknown> | undefined;
  /** Called when a conversation subscribe cannot be established after
   *  retries — e.g. the notifier rejected the join. Without it a dead
   *  subscription fails silently and the module sits idle forever. */
  onError?: ((message: string) => void) | undefined;
}

export interface UimConnector {
  readonly ready: Promise<void>;
  /** Attach the live connector to a conversation; safe to call before init
   *  resolves — the subscribe is applied once the connector exists. Resolves
   *  once this subscribe reached a live socket (a clean return from
   *  `subscribeToEventBasedConversation`). */
  subscribe(conversationName: string): Promise<void>;
  unsubscribe(conversationName: string): void;
  /** Rotate the session token; the connector applies it to REST and socket. */
  setAuthToken(token: string): void;
  dispose(): void;
}

export function initUimConnector(options: UimConnectorOptions): UimConnector {
  let disposed = false;
  let authToken = options.authToken;
  let connector: UiModulesConnectorInstance | undefined;
  let subscribed: string | undefined;
  // Set while our own subscribe() drives subscribeToEventBasedConversation —
  // a socket-gap throw must propagate back so the retry loop sees it. The
  // join guard defers only Google's unguarded internal call sites.
  let directCall = false;
  const cancelPendingJoins = new Set<(name?: string) => void>();
  const ready = (async () => {
    if (options.bundleChannel) {
      await loadUiModule(options.bundleChannel);
    } else {
      await loadUiModule();
    }
    const Ctor = window.UiModulesConnector;
    if (!Ctor) throw new Error('UiModulesConnector is unavailable; common.js did not load');
    connector = new Ctor();
    // Google's own bus handlers call subscribeToConversation directly — from
    // `conversation-initialized` module events and from the post-reconnect
    // join replay — and it throws synchronously whenever the socket is in a
    // gap (initial connect, auth-rotation cycle). Those throws escape the
    // rxjs chain as uncaught page errors. The real subscribers live on the
    // per-library connector instances the top-level connector delegates to,
    // so patch every reachable one: defer the join until the socket is back,
    // and let unsubscribe cancel a pending retry so a dead conversation is
    // never rejoined. Patched before init() so no early module event can slip
    // through unwrapped.
    const patched = new Set<object>();
    const patchJoinGuard = (target: object) => {
      if (patched.has(target)) return;
      const inner = target as {
        subscribeToConversation?: (name: string) => void;
        unsubscribeFromConversation?: (name: string) => void;
      };
      const rawSubscribe = inner.subscribeToConversation;
      const rawUnsubscribe = inner.unsubscribeFromConversation;
      if (!rawSubscribe) return;
      patched.add(target);
      const pending = new Map<string, { retries: number; timer: ReturnType<typeof setTimeout> }>();
      const cancel = (name?: string) => {
        for (const [conversation, retry] of pending) {
          if (name !== undefined && conversation !== name) continue;
          clearTimeout(retry.timer);
          pending.delete(conversation);
        }
      };
      cancelPendingJoins.add(cancel);
      inner.subscribeToConversation = (name: string) => {
        if (disposed) return;
        const previous = pending.get(name);
        if (previous) clearTimeout(previous.timer);
        try {
          rawSubscribe.call(target, name);
          pending.delete(name);
        } catch (error) {
          if (directCall) {
            pending.delete(name);
            throw error;
          }
          const retries = previous?.retries ?? 0;
          if (retries < 10) {
            const retry = { retries: retries + 1, timer: setTimeout(() => {
              if (!disposed && pending.get(name) === retry) inner.subscribeToConversation!(name);
            }, 500) };
            pending.set(name, retry);
          } else {
            pending.delete(name);
            options.onError?.(`Agent Assist could not subscribe to conversation ${name}`);
          }
        }
      };
      if (rawUnsubscribe) {
        inner.unsubscribeFromConversation = (name: string) => {
          cancel(name);
          rawUnsubscribe.call(target, name);
        };
      }
    };
    const patchReachable = () => {
      patchJoinGuard(connector as object);
      for (const value of Object.values(connector as object)) {
        if (value instanceof Map) {
          for (const inner of value.values()) {
            if (inner && typeof inner === 'object') patchJoinGuard(inner);
          }
        }
      }
    };
    patchReachable();
    await connector.init({
      // Always use 'voice' on the connector so Socket.IO event delivery stays
      // active even when the UIM element renders in 'chat' mode.
      channel: 'voice',
      agentDesktop: 'Custom',
      conversationProfileName: options.conversationProfileName,
      apiConfig: {
        authToken,
        customApiEndpoint:
          options.apiEndpoint ?? `${window.location.origin}/api/v1/uim/df`,
      },
      eventBasedConfig: {
        // The client derives the socket path from this URL's pathname +
        // '/socket.io', and reuses apiConfig.authToken as the socket token.
        notifierServerEndpoint:
          options.notifierEndpoint ?? `${window.location.origin}/api/v1/uim`,
        library: 'SocketIo',
      },
      ...(options.uiModuleEventOptions
        ? { uiModuleEventOptions: options.uiModuleEventOptions }
        : {}),
    });
    // The library map is populated during init() — rescan so connectors
    // created there are guarded too.
    patchReachable();
    if (disposed) {
      connector.disconnect();
      return;
    }
  })().catch((error: unknown) => {
    throw error;
  });
  void ready.catch(() => undefined);
  return {
    ready,
    subscribe(conversationName: string) {
      subscribed = conversationName;
      // init() resolving does not mean the notifier socket is up yet — the
      // module throws "Socket is not initialized" if subscribe lands first,
      // so retry briefly until the socket is ready. Resolves on the first
      // clean return; rejects if the retries are exhausted or superseded.
      return new Promise<void>((resolve, reject) => {
        void ready.then(() => {
          let attempts = 0;
          const attempt = () => {
            if (subscribed !== conversationName) {
              reject(new Error(`Subscribe to ${conversationName} was superseded`));
              return;
            }
            if (disposed) {
              reject(new Error("Connector disposed before subscribe completed"));
              return;
            }
            try {
              directCall = true;
              try {
                connector?.subscribeToEventBasedConversation(conversationName);
              } finally {
                directCall = false;
              }
              // A clean return means the join reached a live socket; hosts
              // gate presentation mount on this so the module's own init
              // pipeline never hits a dead socket.
              resolve();
            } catch {
              attempts += 1;
              if (attempts < 10) setTimeout(attempt, 500);
              else {
                const message =
                  `Agent Assist could not subscribe to conversation ${conversationName}`;
                options.onError?.(message);
                reject(new Error(message));
              }
            }
          };
          attempt();
        }).catch((error: unknown) => reject(error));
      });
    },
    unsubscribe(conversationName: string) {
      if (subscribed === conversationName) subscribed = undefined;
      for (const cancel of cancelPendingJoins) cancel(conversationName);
      void ready.then(() => {
        for (const cancel of cancelPendingJoins) cancel(conversationName);
        connector?.unsubscribeFromEventBasedConversation(conversationName);
      }).catch(() => undefined);
    },
    setAuthToken(token: string) {
      if (disposed || token === authToken) return;
      authToken = token;
      try {
        connector?.setAuthToken(token);
      } catch {
        // setAuthToken disconnects and reconnects the socket, then replays
        // joined conversations; the replay can land while the socket is
        // still down and throw synchronously. The token is stored on the
        // connector config before the throw, and the next attach() join
        // re-establishes the room, so the throw is safe to absorb.
      }
    },
    dispose() {
      if (disposed) return;
      disposed = true;
      for (const cancel of cancelPendingJoins) cancel();
      cancelPendingJoins.clear();
      const name = subscribed;
      subscribed = undefined;
      if (name) {
        try {
          connector?.unsubscribeFromEventBasedConversation(name);
        } catch {
          // The socket may already be down; teardown continues regardless.
        }
      }
      // Google's disconnect() clears socket listeners but leaves the
      // connector's page-global event-bus subscriptions registered — a later
      // module mount would still drive them. Neuter immediately so a disposed
      // connector can never act on the bus again; the socket itself dies a
      // beat later so the module's in-flight teardown work can settle.
      const stale = connector;
      connector = undefined;
      if (!stale) return;
      const neuter = (target: object) => {
        const dead = target as Record<string, unknown>;
        for (const key of [
          'subscribeToConversation',
          'subscribeToEventBasedConversation',
          'unsubscribeFromConversation',
          'unsubscribeFromEventBasedConversation',
          'setAuthToken',
        ]) {
          if (typeof dead[key] === 'function') dead[key] = () => {};
        }
      };
      neuter(stale);
      for (const value of Object.values(stale)) {
        if (value instanceof Map) {
          for (const inner of value.values()) {
            if (inner && typeof inner === 'object') neuter(inner);
          }
        }
      }
      setTimeout(() => stale.disconnect(), 2_000);
    },
  };
}
