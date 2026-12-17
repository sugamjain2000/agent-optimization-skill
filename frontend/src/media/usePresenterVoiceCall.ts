import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import type { ProvisionalTranscriptTurn } from "../state/conversationState";

import type {
  PresenterAuthority,
  PresenterCallResponse,
} from "../hosts/console/presenterApi";
import {
  PresenterVoiceConnection,
  type PresenterLegState,
  type PresenterVoiceConnectionEvent,
  type PresenterVoiceConnectionOptions,
} from "./PresenterVoiceConnection";
import { createMediaSessionId, type MediaRole } from "./protocol";
import { preflightVoiceMedia, type VoiceResourcePort } from "./VoiceMediaResources";

interface PresenterConnectionPort {
  beginSpeak(role: MediaRole): boolean;
  close(options: { closeResources: boolean }): Promise<void>;
  connect(): void;
  endSpeak(role: MediaRole): boolean;
  markCallActive(): void;
  pauseForReconnect(): void;
  setAgentMuted(muted: boolean): void;
}

export interface PresenterVoiceViewState {
  muted: boolean;
  reconnecting: boolean;
  provisionalTranscripts: ProvisionalTranscriptTurn[];
  errorMessage: string | null;
  legs: Record<MediaRole, PresenterLegState>;
  needsUserGesture: boolean;
  needsReconnect: boolean;
  ready: boolean;
  requestedRole: MediaRole | null;
  speakingRole: MediaRole | null;
}

export type PresenterSpeakGesture =
  | { kind: "keyboard"; key: " " | "Enter" }
  | { kind: "pointer"; pointerId: number };

const defaultState: PresenterVoiceViewState = {
  muted: false,
  reconnecting: false,
  provisionalTranscripts: [],
  errorMessage: null,
  legs: { caller: "awaiting", agent: "awaiting" },
  needsUserGesture: false,
  needsReconnect: false,
  ready: false,
  requestedRole: null,
  speakingRole: null,
};

interface UsePresenterVoiceCallOptions {
  authority: PresenterAuthority | null;
  call: PresenterCallResponse | null;
  latestSequence: number;
  replayReady: boolean;
  createConnection?: ((options: PresenterVoiceConnectionOptions) => PresenterConnectionPort) | undefined;
  prepareResources?: (() => Promise<VoiceResourcePort>) | undefined;
  initialResources?: VoiceResourcePort | undefined;
  permissionTimeoutMs?: number | undefined;
}

const DEFAULT_PERMISSION_TIMEOUT_MS = 20_000;
/** Bounded automatic recovery before the manual reconnect control appears. */
const AUTO_RECONNECT_DELAYS_MS = [500, 1_000, 2_000, 4_000, 8_000];

function terminal(call: PresenterCallResponse | null): boolean {
  return Boolean(call && ["complete", "expired", "failed", "declined"].includes(call.state));
}

function defaultConnection(options: PresenterVoiceConnectionOptions): PresenterConnectionPort {
  return new PresenterVoiceConnection(options);
}

export function usePresenterVoiceCall({
  authority,
  call,
  latestSequence,
  replayReady,
  createConnection = defaultConnection,
  prepareResources = preflightVoiceMedia,
  initialResources,
  permissionTimeoutMs = DEFAULT_PERMISSION_TIMEOUT_MS,
}: UsePresenterVoiceCallOptions) {
  const mutedRef = useRef(false);
  const reconnectPendingRef = useRef(false);
  const connectionRef = useRef<PresenterConnectionPort | null>(null);
  const connectionOwnershipRef = useRef<string | null>(null);
  const resourcesRef = useRef<VoiceResourcePort | null>(initialResources ?? null);
  const prepareRef = useRef<Promise<boolean> | null>(null);
  const closeQueueRef = useRef<Promise<void>>(Promise.resolve());
  const pressedGestureRef = useRef<PresenterSpeakGesture | null>(null);
  const pressedRoleRef = useRef<MediaRole | null>(null);
  const ownershipRef = useRef<string | null>(call?.callId ?? null);
  const authorityIdentityRef = useRef<string | null>(authority
    ? `${authority.controllerId}:${authority.epoch}`
    : null);
  const currentAuthorityIdentityRef = useRef<string | null>(authorityIdentityRef.current);
  currentAuthorityIdentityRef.current = authority
    ? `${authority.controllerId}:${authority.epoch}`
    : null;
  const ownershipVersionRef = useRef(0);
  const autoRetryAttemptRef = useRef(0);
  const autoRetryTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const reconnectVoiceRef = useRef<() => Promise<void>>(async () => undefined);
  const [reconnectVersion, setReconnectVersion] = useState(0);
  const [preparing, setPreparing] = useState(false);
  const [resourcesHeld, setResourcesHeld] = useState(Boolean(initialResources && !initialResources.closed));
  const [state, setState] = useState<PresenterVoiceViewState>(defaultState);
  const mountedRef = useRef(false);
  const preparationVersionRef = useRef(0);
  const connectAttemptVersionRef = useRef(0);
  const currentAuthorityRef = useRef(authority);
  const currentCallRef = useRef(call);
  const currentLatestSequenceRef = useRef(latestSequence);
  const currentReplayReadyRef = useRef(replayReady);
  currentAuthorityRef.current = authority;
  currentCallRef.current = call;
  currentLatestSequenceRef.current = latestSequence;
  currentReplayReadyRef.current = replayReady;
  // Browser BiDi mic legs exist only for the browser-microphone transport; a
  // twilio_phone call's audio arrives through the phone leg, so this host
  // opens no sockets or media resources for it.
  const voice = call?.modality === "voice" && call.audioTransport === "browser_microphone";
  const callId = call?.callId ?? null;

  const closeCurrent = useCallback((closeResources: boolean): Promise<void> => {
    connectAttemptVersionRef.current += 1;
    const connection = connectionRef.current;
    connectionRef.current = null;
    connectionOwnershipRef.current = null;
    const resources = closeResources ? resourcesRef.current : null;
    if (closeResources) resourcesRef.current = null;
    const close = async () => {
      if (connection) {
        await connection.close({ closeResources });
      } else if (resources && !resources.closed) {
        await resources.close();
      }
      if (mountedRef.current) setResourcesHeld(Boolean(resourcesRef.current && !resourcesRef.current.closed) || connectionRef.current !== null);
    };
    const queued = closeQueueRef.current.then(close, close);
    closeQueueRef.current = queued.catch(() => undefined);
    return queued;
  }, []);

  /** Cancels a pending scheduled retry without touching the attempt count. */
  const clearAutoRetry = useCallback(() => {
    if (autoRetryTimerRef.current !== null) {
      clearTimeout(autoRetryTimerRef.current);
      autoRetryTimerRef.current = null;
    }
  }, []);

  /** Cancels a pending retry and forgets prior attempts: End, takeover, and
   * disposal all give up on the current backoff sequence entirely. */
  const resetAutoRetry = useCallback(() => {
    clearAutoRetry();
    autoRetryAttemptRef.current = 0;
  }, [clearAutoRetry]);

  /** Schedules the next bounded automatic reconnect via the same recovery
   * path as a manual click. Returns false once the backoff is exhausted, at
   * which point the manual reconnect control should appear. Idempotent: a
   * failure that fires both "replace" and "error" for the same underlying
   * cause schedules only once. */
  const scheduleAutoRetry = useCallback((): boolean => {
    if (autoRetryTimerRef.current !== null) return true;
    const attempt = autoRetryAttemptRef.current;
    if (attempt >= AUTO_RECONNECT_DELAYS_MS.length) return false;
    autoRetryAttemptRef.current = attempt + 1;
    autoRetryTimerRef.current = setTimeout(() => {
      autoRetryTimerRef.current = null;
      void reconnectVoiceRef.current();
    }, AUTO_RECONNECT_DELAYS_MS[attempt]);
    return true;
  }, []);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      preparationVersionRef.current += 1;
      resetAutoRetry();
    };
  }, [resetAutoRetry]);

  const handleEvent = useCallback((event: PresenterVoiceConnectionEvent) => {
    if (event.type === "leg.state") {
      setState((current) => ({
        ...current,
        legs: { ...current.legs, [event.role]: event.state },
      }));
    } else if (event.type === "ready") {
      reconnectPendingRef.current = false;
      resetAutoRetry();
      setState((current) => ({
        ...current,
        errorMessage: null,
        needsUserGesture: false,
        needsReconnect: false,
        ready: true,
        reconnecting: false,
      }));
    } else if (event.type === "transcript") {
      const { transcript } = event;
      const authorRole = transcript.role === "caller" ? "end_user" : "human_agent";
      setState(current => {
        const draft: ProvisionalTranscriptTurn = { authorRole, messageId: transcript.transcriptId,
          text: transcript.text, final: transcript.type === "transcript.provisional-final" };
        const index = current.provisionalTranscripts.findIndex(turn => turn.authorRole === authorRole);
        const provisionalTranscripts = [...current.provisionalTranscripts];
        if (index < 0) provisionalTranscripts.push(draft);
        else provisionalTranscripts[index] = draft;
        return { ...current, provisionalTranscripts };
      });
    } else if (event.type === "speak.state") {
      if (event.role === null) pressedRoleRef.current = null;
      if (event.role === null) pressedGestureRef.current = null;
      setState((current) => ({
        ...current,
        requestedRole: event.role === null ? null : current.requestedRole,
        speakingRole: event.role,
      }));
    } else if (event.type === "replace") {
      reconnectPendingRef.current = false;
      pressedRoleRef.current = null;
      pressedGestureRef.current = null;
      if (event.reason === "device") {
        // The microphone itself is gone; no amount of retrying a socket
        // will bring it back. Require an explicit gesture, as before.
        resetAutoRetry();
        setState((current) => ({
          ...current,
          reconnecting: false,
          provisionalTranscripts: [],
          needsUserGesture: true,
          needsReconnect: true,
          ready: false,
          requestedRole: null,
          speakingRole: null,
        }));
        void closeCurrent(true);
        return;
      }
      // Every retryable presenter failure (handshake, liveness, route-ack,
      // periodic refresh, backpressure) reaches this "replace" branch, so
      // scheduling here alone cannot double-count the paired "error" below.
      const scheduled = scheduleAutoRetry();
      setState((current) => ({
        ...current,
        reconnecting: false,
        provisionalTranscripts: [],
        needsUserGesture: false,
        needsReconnect: !scheduled,
        ready: false,
        requestedRole: null,
        speakingRole: null,
      }));
    } else if (event.type === "error") {
      reconnectPendingRef.current = false;
      pressedRoleRef.current = null;
      pressedGestureRef.current = null;
      setState((current) => ({
        ...current,
        reconnecting: false,
        provisionalTranscripts: [],
        errorMessage: event.message,
        // A retryable error always accompanies a "replace" just handled
        // above; keep whatever it decided rather than forcing the button.
        needsReconnect: event.retryable ? current.needsReconnect : false,
        ready: false,
        requestedRole: null,
        speakingRole: null,
      }));
      if (!event.retryable) {
        resetAutoRetry();
        void closeCurrent(true);
      }
    } else if (event.type === "terminal") {
      reconnectPendingRef.current = false;
      resetAutoRetry();
      setState(defaultState);
      pressedRoleRef.current = null;
      pressedGestureRef.current = null;
      void closeCurrent(true);
    }
  }, [closeCurrent, resetAutoRetry, scheduleAutoRetry]);

  const prepareVoice = useCallback(async (): Promise<boolean> => {
    if (resourcesRef.current && !resourcesRef.current.closed) return true;
    if (prepareRef.current) {
      return prepareRef.current;
    }
    setPreparing(true);
    const version = preparationVersionRef.current;
    const authorityIdentity = currentAuthorityIdentityRef.current;
    const pending = (async (): Promise<boolean> => {
      let timedOut = false;
      let timer: number | null = null;

      const resourcePromise = (async () => {
        try {
          const res = await prepareResources();
          if (
            timedOut
            || !mountedRef.current
            || version !== preparationVersionRef.current
            || authorityIdentity === null
            || currentAuthorityIdentityRef.current !== authorityIdentity
          ) {
            await res.close();
            return null;
          }
          return res;
        } catch (error) {
          if (timedOut) return null;
          throw error;
        }
      })();

      const timeoutPromise = new Promise<null>((resolve) => {
        timer = window.setTimeout(() => {
          timedOut = true;
          resolve(null);
        }, permissionTimeoutMs);
      });

      let resources: VoiceResourcePort | null;
      try {
        resources = await Promise.race([resourcePromise, timeoutPromise]);
      } catch (error) {
        if (mountedRef.current && version === preparationVersionRef.current) {
          setState((current) => ({
            ...current,
            errorMessage: error instanceof Error
              ? error.message
              : "Microphone access is required for presenter voice.",
            needsUserGesture: true,
            needsReconnect: true,
          }));
        }
        return false;
      } finally {
        if (timer !== null) {
          window.clearTimeout(timer);
        }
      }

      if (timedOut || resources === null) {
        if (mountedRef.current && version === preparationVersionRef.current) {
          setState((current) => ({
            ...current,
            errorMessage: "Microphone permission prompt timed out. Click Start to try again.",
            needsUserGesture: true,
            needsReconnect: true,
          }));
        }
        return false;
      }

      resourcesRef.current = resources;
      if (mountedRef.current) setResourcesHeld(true);
      setState((current) => ({
        ...current,
        errorMessage: null,
        needsReconnect: false,
        needsUserGesture: false,
      }));
      return true;
    })();
    prepareRef.current = pending;
    try {
      return await pending;
    } finally {
      if (prepareRef.current === pending) prepareRef.current = null;
      if (mountedRef.current) setPreparing(false);
    }
  }, [permissionTimeoutMs, prepareResources]);

  const connectCurrent = useCallback(async (): Promise<boolean> => {
    const attemptVersion = connectAttemptVersionRef.current + 1;
    connectAttemptVersionRef.current = attemptVersion;
    const expectedAuthorityIdentity = currentAuthorityIdentityRef.current;
    const expectedCallId = currentCallRef.current?.callId ?? null;
    await closeQueueRef.current;
    const currentCall = currentCallRef.current;
    const currentAuthority = currentAuthorityRef.current;
    const resources = resourcesRef.current;
    if (
      !mountedRef.current
      || connectAttemptVersionRef.current !== attemptVersion
      || expectedAuthorityIdentity === null
      || currentAuthorityIdentityRef.current !== expectedAuthorityIdentity
      || currentCall?.callId !== expectedCallId
      || connectionRef.current
      || !resources
      || resources.closed
      || !currentCall
      || currentCall.modality !== "voice"
      || currentCall.audioTransport !== "browser_microphone"
      || currentAuthority === null
      || !currentReplayReadyRef.current
      || terminal(currentCall)
    ) return false;
    let connection: PresenterConnectionPort | null = null;
    connection = createConnection({
      callId: currentCall.callId,
      clientVersion: "0.1.0",
      controllerEpoch: currentAuthority.epoch,
      controllerId: currentAuthority.controllerId,
      lastSequence: currentLatestSequenceRef.current,
      mediaSessionId: createMediaSessionId(),
      onEvent: (event) => {
        if (connectionRef.current === connection
          && currentCallRef.current?.callId === expectedCallId
          && currentAuthorityIdentityRef.current === expectedAuthorityIdentity) handleEvent(event);
      },
      resources,
    });
    connectionRef.current = connection;
    connectionOwnershipRef.current = `${currentCall.callId}:${expectedAuthorityIdentity}`;
    setState({
      ...defaultState,
      muted: mutedRef.current,
      reconnecting: reconnectPendingRef.current,
      legs: { caller: "connecting", agent: "connecting" },
    });
    connection.setAgentMuted(mutedRef.current);
    connection.connect();
    if (currentCall.state === "active") connection.markCallActive();
    if (currentCall.state === "reconnecting") connection.pauseForReconnect();
    return true;
  }, [createConnection, handleEvent]);

  useEffect(() => {
    const previousCallId = ownershipRef.current;
    if (previousCallId !== callId) {
      ownershipRef.current = callId;
      mutedRef.current = false;
      reconnectPendingRef.current = false;
      pressedRoleRef.current = null;
      pressedGestureRef.current = null;
      // A prepared microphone intentionally survives the unknown outcome of
      // Start Voice. Once a concrete call existed, any identity change owns a
      // full teardown.
      if (previousCallId !== null) {
        preparationVersionRef.current += 1;
        resetAutoRetry();
        void closeCurrent(true);
      }
      setState(defaultState);
    }
    const version = ownershipVersionRef.current + 1;
    ownershipVersionRef.current = version;
    return () => {
      queueMicrotask(() => {
        if (ownershipVersionRef.current !== version) return;
        pressedRoleRef.current = null;
        pressedGestureRef.current = null;
        resetAutoRetry();
        void closeCurrent(true);
      });
    };
  }, [callId, closeCurrent, resetAutoRetry]);

  useEffect(() => {
    const identity = authority ? `${authority.controllerId}:${authority.epoch}` : null;
    const previous = authorityIdentityRef.current;
    authorityIdentityRef.current = identity;
    if (identity === null) {
      mutedRef.current = false;
      reconnectPendingRef.current = false;
      preparationVersionRef.current += 1;
      pressedRoleRef.current = null;
      pressedGestureRef.current = null;
      resetAutoRetry();
      void closeCurrent(true);
      setState(defaultState);
      return;
    }
    if (previous !== null && previous !== identity) {
      reconnectPendingRef.current = false;
      preparationVersionRef.current += 1;
      pressedRoleRef.current = null;
      pressedGestureRef.current = null;
      resetAutoRetry();
      setState(defaultState);
      void closeCurrent(false);
      setReconnectVersion((value) => value + 1);
    }
  }, [authority, closeCurrent, resetAutoRetry]);

  useEffect(() => {
    if (call && (!voice || terminal(call))) {
      preparationVersionRef.current += 1;
      mutedRef.current = false;
      reconnectPendingRef.current = false;
      pressedRoleRef.current = null;
      pressedGestureRef.current = null;
      resetAutoRetry();
      void closeCurrent(true);
      setState(defaultState);
      return;
    }
    if (voice && replayReady) void connectCurrent();
  }, [authority, call, connectCurrent, reconnectVersion, replayReady, resetAutoRetry, voice]);

  useEffect(() => {
    if (
      voice
      && authority !== null
      && !terminal(call)
      && (!resourcesRef.current || resourcesRef.current.closed)
      && connectionRef.current === null
    ) {
      setState((current) => ({
        ...current,
        needsReconnect: true,
        needsUserGesture: true,
      }));
    }
  }, [authority, call, voice]);

  useEffect(() => {
    const connection = connectionRef.current;
    if (!connection || !call) return;
    if (call.state === "active") connection.markCallActive();
    if (call.state === "reconnecting") connection.pauseForReconnect();
  }, [call?.state]);

  const endSpeak = useCallback((role?: MediaRole, gesture?: PresenterSpeakGesture) => {
    const owner = pressedRoleRef.current;
    if (owner === null || (role !== undefined && role !== owner)) return;
    const ownerGesture = pressedGestureRef.current;
    if (gesture !== undefined && !sameGesture(ownerGesture, gesture)) return;
    pressedRoleRef.current = null;
    pressedGestureRef.current = null;
    connectionRef.current?.endSpeak(owner);
    setState((current) => ({ ...current, requestedRole: null, speakingRole: null }));
  }, []);

  useEffect(() => {
    const onBlur = () => endSpeak();
    const onVisibility = () => {
      if (document.visibilityState === "hidden") endSpeak();
    };
    const onPointerRelease = (event: PointerEvent) => {
      endSpeak(undefined, { kind: "pointer", pointerId: event.pointerId });
    };
    const onKeyRelease = (event: KeyboardEvent) => {
      if (event.key === " " || event.key === "Enter") {
        endSpeak(undefined, { kind: "keyboard", key: event.key });
      }
    };
    window.addEventListener("blur", onBlur);
    window.addEventListener("pointerup", onPointerRelease);
    window.addEventListener("pointercancel", onPointerRelease);
    window.addEventListener("keyup", onKeyRelease);
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      window.removeEventListener("blur", onBlur);
      window.removeEventListener("pointerup", onPointerRelease);
      window.removeEventListener("pointercancel", onPointerRelease);
      window.removeEventListener("keyup", onKeyRelease);
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, [endSpeak]);

  const beginSpeak = useCallback((role: MediaRole, gesture?: PresenterSpeakGesture): boolean => {
    if (!state.ready || pressedRoleRef.current !== null || (role === "agent" && mutedRef.current)) return false;
    const accepted = connectionRef.current?.beginSpeak(role) ?? false;
    if (accepted) {
      pressedRoleRef.current = role;
      pressedGestureRef.current = gesture ?? null;
      setState((current) => ({ ...current, requestedRole: role }));
    }
    return accepted;
  }, [call?.state, state.ready]);

  const toggleMute = useCallback(() => {
    const muted = !mutedRef.current;
    mutedRef.current = muted;
    if (muted && pressedRoleRef.current === "agent") endSpeak("agent");
    connectionRef.current?.setAgentMuted(muted);
    setState(current => ({ ...current, muted }));
  }, [endSpeak]);

  const reconnectVoice = useCallback(async (): Promise<void> => {
    const expectedCall = currentCallRef.current;
    const expectedAuthority = currentAuthorityIdentityRef.current;
    if (reconnectPendingRef.current || !expectedCall || terminal(expectedCall)
      || expectedCall.modality !== "voice"
      || expectedCall.audioTransport !== "browser_microphone"
      || expectedAuthority === null) return;
    reconnectPendingRef.current = true;
    pressedRoleRef.current = null;
    pressedGestureRef.current = null;
    setState(current => ({ ...current, reconnecting: true, ready: false,
      requestedRole: null, speakingRole: null, provisionalTranscripts: [] }));
    const stillOwned = () => mountedRef.current
      && currentCallRef.current?.callId === expectedCall.callId
      && !terminal(currentCallRef.current)
      && currentAuthorityIdentityRef.current === expectedAuthority;
    try {
      await closeCurrent(false);
      if (!stillOwned()) return;
      if (!resourcesRef.current || resourcesRef.current.closed) {
        const prepared = await prepareVoice();
        if (!stillOwned()) return;
        if (!prepared) {
          reconnectPendingRef.current = false;
          setState(current => ({ ...current, reconnecting: false }));
          return;
        }
      }
      setState(current => ({ ...current, errorMessage: null,
        needsReconnect: false, needsUserGesture: false,
        legs: { caller: "connecting", agent: "connecting" } }));
      // Keep the action pending through both socket handshakes. Ready/error
      // settles it, and identity changes invalidate the entire attempt.
      setReconnectVersion(value => value + 1);
    } catch (error) {
      if (!stillOwned()) return;
      reconnectPendingRef.current = false;
      setState(current => ({ ...current, reconnecting: false, needsReconnect: true,
        errorMessage: error instanceof Error ? error.message : "Audio could not reconnect." }));
    }
  }, [closeCurrent, prepareVoice]);
  // A scheduled auto-retry calls through this ref so it always reaches the
  // latest reconnectVoice closure without becoming a dependency of the
  // scheduler itself (which must stay stable across renders).
  reconnectVoiceRef.current = reconnectVoice;

  const abandonPreparedVoice = useCallback(async (): Promise<void> => {
    preparationVersionRef.current += 1;
    reconnectPendingRef.current = false;
    mutedRef.current = false;
    pressedRoleRef.current = null;
    pressedGestureRef.current = null;
    resetAutoRetry();
    await closeCurrent(true);
    setState(defaultState);
  }, [closeCurrent, resetAutoRetry]);

  const ownershipKey = callId && currentAuthorityIdentityRef.current
    ? `${callId}:${currentAuthorityIdentityRef.current}`
    : null;
  const viewState = connectionOwnershipRef.current !== ownershipKey
    ? {
      ...state,
      provisionalTranscripts: [],
      ready: false,
      requestedRole: null,
      speakingRole: null,
    }
    : state;

  return useMemo(() => ({
    abandonPreparedVoice,
    active: voice,
    beginSpeak,
    endSpeak,
    prepareVoice,
    preparing,
    resourcesHeld,
    reconnectVoice,
    toggleMute,
    state: viewState,
  }), [
    abandonPreparedVoice,
    beginSpeak,
    endSpeak,
    prepareVoice,
    preparing,
    resourcesHeld,
    reconnectVoice,
    toggleMute,
    viewState,
    voice,
  ]);
}

function sameGesture(
  current: PresenterSpeakGesture | null,
  candidate: PresenterSpeakGesture,
): boolean {
  if (current?.kind === "pointer" && candidate.kind === "pointer") {
    return current.pointerId === candidate.pointerId;
  }
  if (current?.kind === "keyboard" && candidate.kind === "keyboard") {
    return current.key === candidate.key;
  }
  return false;
}
