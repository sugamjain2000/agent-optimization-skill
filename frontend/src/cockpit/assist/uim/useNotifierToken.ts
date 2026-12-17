import { useEffect, useState } from "react";

interface NotifierToken {
  /** Session-bound socket token; the connector sends it as the REST
   *  Authorization header and the Socket.IO auth token. */
  token: string;
  /** Conversation profile the module initializes against. */
  conversationProfile: string;
  /** Reserved placeholder conversation the module shows while no call binds. */
  standbyConversation?: string | undefined;
  /** Provider conversation bound to the requested call, when the gateway has
   *  one. Absent before a call binds; the module keeps showing standby. */
  conversation?: string | undefined;
}

/** The gateway's UIM session check resolves controller authority by session
 *  cookie: a paired-room Agent seat presents `X-Pilot-Controller-*`, an
 *  admitted presenter session presents `X-Presenter-Controller-*`. The host
 *  knows which scheme its session uses. */
export interface NotifierAuthority {
  controllerId: string;
  epoch: number;
  scheme: "presenter" | "paired";
}

export type NotifierStatus = "off" | "loading" | "ready" | "unconfigured" | "failed";

interface NotifierState {
  status: NotifierStatus;
  token: NotifierToken | undefined;
}

class TokenRouteError extends Error {
  readonly status: number;
  constructor(status: number) {
    super(`notifier-token failed: HTTP ${status}`);
    this.status = status;
  }
}

function authorityHeaders(authority: NotifierAuthority): Record<string, string> {
  const [idHeader, epochHeader] = authority.scheme === "paired"
    ? ["X-Pilot-Controller-ID", "X-Pilot-Controller-Epoch"]
    : ["X-Presenter-Controller-ID", "X-Presenter-Controller-Epoch"];
  return { [idHeader]: authority.controllerId, [epochHeader]: String(authority.epoch) };
}

const REFRESH_MS = 50 * 60 * 1000;
const RETRY_MS = 10 * 1000;

interface CachedNotifierEntry {
  cacheKey: string;
  fetchRef: typeof fetch;
  token: NotifierToken;
  expiresAt: number;
}

let cachedEntry: CachedNotifierEntry | undefined;

function buildCacheKey(
  callId: string | null,
  controllerId: string | undefined,
  epoch: number | undefined,
  scheme: NotifierAuthority["scheme"] | undefined,
): string | null {
  if (!controllerId || epoch === undefined || !scheme) return null;
  return `${scheme}:${controllerId}:${epoch}:${callId ?? ""}`;
}

function getCachedToken(cacheKey: string | null): NotifierToken | undefined {
  if (
    cacheKey !== null &&
    cachedEntry &&
    cachedEntry.cacheKey === cacheKey &&
    cachedEntry.fetchRef === window.fetch &&
    Date.now() < cachedEntry.expiresAt
  ) {
    return cachedEntry.token;
  }
  return undefined;
}

export function clearNotifierTokenCache(): void {
  cachedEntry = undefined;
}

async function fetchNotifierToken(
  callId: string | null,
  authority: NotifierAuthority,
  signal: AbortSignal,
): Promise<NotifierToken> {
  const trace = crypto.randomUUID().replaceAll("-", "");
  const response = await fetch("/api/v1/uim/notifier-token", {
    method: "POST",
    credentials: "same-origin",
    signal,
    headers: {
      "Content-Type": "application/json",
      "X-Correlation-ID": trace,
      traceparent: `00-${trace}-${trace.slice(0, 16)}-01`,
      ...authorityHeaders(authority),
    },
    body: JSON.stringify(callId ? { callId } : {}),
  });
  if (!response.ok) throw new TokenRouteError(response.status);
  const data: unknown = await response.json().catch(() => null);
  if (typeof data !== "object" || data === null) {
    throw new Error("The server returned an invalid notifier token.");
  }
  const record = data as Record<string, unknown>;
  if (typeof record.token !== "string" || typeof record.conversationProfile !== "string") {
    throw new Error("The server returned an invalid notifier token.");
  }
  return {
    token: record.token,
    conversationProfile: record.conversationProfile,
    standbyConversation: typeof record.standbyConversation === "string" ? record.standbyConversation : undefined,
    conversation: typeof record.conversation === "string" ? record.conversation : undefined,
  };
}

/** Resilient session-bound socket token state machine for the UIM connector.
 *  Keeps a valid token across transient refresh glitches, retries failed
 *  requests every 10s, and distinguishes 404/405 (`unconfigured`) and 409 (`off`). */
export function useNotifierTokenState(
  enabled: boolean,
  callId?: string | null,
  authority?: NotifierAuthority | null,
): NotifierState {
  const controllerId = authority?.controllerId;
  const epoch = authority?.epoch;
  const scheme = authority?.scheme;
  const normalizedCallId = callId ?? null;
  const cacheKey = buildCacheKey(normalizedCallId, controllerId, epoch, scheme);

  const [state, setState] = useState<NotifierState>(() => {
    if (!enabled) return { status: "off", token: undefined };
    if (cacheKey === null) return { status: "loading", token: undefined };
    const cached = getCachedToken(cacheKey);
    return cached ? { status: "ready", token: cached } : { status: "loading", token: undefined };
  });

  useEffect(() => {
    if (!enabled) {
      setState({ status: "off", token: undefined });
      return;
    }
    if (controllerId === undefined || epoch === undefined || scheme === undefined || cacheKey === null) {
      setState({ status: "loading", token: undefined });
      return;
    }

    const resolved: NotifierAuthority = { controllerId, epoch, scheme };
    let cancelled = false;
    let retryTimer: number | undefined;
    const controller = new AbortController();

    const cached = getCachedToken(cacheKey);
    setState((previous) => {
      if (cached) return { status: "ready", token: cached };
      if (previous.token && cachedEntry?.cacheKey === cacheKey) return previous;
      return { status: "loading", token: undefined };
    });

    const runFetch = async (signal?: AbortSignal) => {
      window.clearTimeout(retryTimer);
      try {
        const token = await fetchNotifierToken(
          normalizedCallId,
          resolved,
          signal ?? new AbortController().signal,
        );
        cachedEntry = {
          cacheKey,
          fetchRef: window.fetch,
          token,
          expiresAt: Date.now() + REFRESH_MS,
        };
        if (!cancelled) {
          setState({ status: "ready", token });
        }
      } catch (failure) {
        if (cancelled) return;
        if (failure instanceof TokenRouteError && (failure.status === 404 || failure.status === 405)) {
          cachedEntry = undefined;
          setState({ status: "unconfigured", token: undefined });
          return;
        }
        if (failure instanceof TokenRouteError && failure.status === 409) {
          cachedEntry = undefined;
          setState({ status: "off", token: undefined });
          return;
        }
        if (failure instanceof TokenRouteError && (failure.status === 401 || failure.status === 403)) {
          cachedEntry = undefined;
          setState({ status: "failed", token: undefined });
          retryTimer = window.setTimeout(() => void runFetch(), RETRY_MS);
          return;
        }
        // Keep an unexpired token through a transient 5xx/network failure; otherwise surface failed and retry.
        setState((previous) =>
          previous.token && cachedEntry?.cacheKey === cacheKey && Date.now() < cachedEntry.expiresAt
            ? previous
            : { status: "failed", token: undefined },
        );
        retryTimer = window.setTimeout(() => void runFetch(), RETRY_MS);
      }
    };

    void runFetch(controller.signal);
    const refreshTimer = window.setInterval(() => void runFetch(), REFRESH_MS);
    return () => {
      cancelled = true;
      controller.abort();
      window.clearInterval(refreshTimer);
      window.clearTimeout(retryTimer);
    };
  }, [enabled, normalizedCallId, controllerId, epoch, scheme, cacheKey]);

  return state;
}

export function useNotifierToken(
  enabled: boolean,
  callId?: string | null,
  authority?: NotifierAuthority | null,
): NotifierToken | undefined {
  return useNotifierTokenState(enabled, callId, authority).token;
}
