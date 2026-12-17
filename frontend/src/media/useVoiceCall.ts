import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import type { CallResponse, RoomRole } from "../hosts/paired/roomApi";
import type { ProvisionalTranscriptTurn } from "../state/conversationState";
import { VoiceMediaConnection, type VoiceConnectionEvent } from "./VoiceMediaConnection";
import { createMediaSessionId, type MediaConnection } from "./protocol";
import { disposePreparedVoiceMedia, takePreparedVoiceMedia } from "./preparedMedia";
import { preflightVoiceMedia, type VoiceResourcePort } from "./VoiceMediaResources";

export interface VoiceCallViewState {
  degradedMessage: string | null;
  errorMessage: string | null;
  localConnection: MediaConnection;
  muted: boolean;
  needsReconnect: boolean;
  peerConnection: MediaConnection;
  peerMuted: boolean;
  playbackBlocked: boolean;
  /** Both speakers' live interim rows, one per speaker, settled by server
   * identity (transcriptId). Never persisted or sent as Replay events. */
  provisionalTranscripts: ProvisionalTranscriptTurn[];
}

const defaultState: VoiceCallViewState = {
  degradedMessage: null,
  errorMessage: null,
  localConnection: "awaiting",
  muted: false,
  needsReconnect: false,
  peerConnection: "awaiting",
  peerMuted: false,
  playbackBlocked: false,
  provisionalTranscripts: [],
};

/** Bounded automatic recovery before the manual reconnect control appears. */
const AUTO_RECONNECT_DELAYS_MS = [500, 1_000, 2_000, 4_000, 8_000];

interface UseVoiceCallOptions {
  call: CallResponse | undefined | null;
  controllerId: string;
  controllerEpoch: number | undefined;
  latestSequence: number;
  replayReady: boolean;
  role: RoomRole;
}

function terminal(call: CallResponse | undefined | null): boolean {
  return Boolean(call && ["complete", "expired", "failed", "declined"].includes(call.state));
}

export function useVoiceCall({
  call,
  controllerId,
  controllerEpoch,
  latestSequence,
  replayReady,
  role,
}: UseVoiceCallOptions) {
  const connectionRef = useRef<VoiceMediaConnection | null>(null);
  const resourcesRef = useRef<VoiceResourcePort | null>(null);
  const closeQueueRef = useRef<Promise<void>>(Promise.resolve());
  const reconnectAttemptRef = useRef(0);
  const ownershipVersionRef = useRef(0);
  const ownershipIdentityRef = useRef<{ callId: string; role: RoomRole } | null>(null);
  const autoRetryAttemptRef = useRef(0);
  const autoRetryTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const reconnectAudioRef = useRef<() => Promise<void>>(async () => undefined);
  const [state, setState] = useState<VoiceCallViewState>(defaultState);
  const voice = call?.modality === "voice";
  const callId = call?.callId ?? "";

  const closeCurrent = useCallback((closeResources: boolean): Promise<void> => {
    const connection = connectionRef.current;
    connectionRef.current = null;
    const resources = closeResources ? resourcesRef.current : null;
    if (closeResources) resourcesRef.current = null;
    const close = async () => {
      if (connection) {
        await connection.close({ closeResources });
      } else if (resources) {
        await resources.close();
      }
    };
    const queuedClose = closeQueueRef.current.then(close, close);
    closeQueueRef.current = queuedClose.catch(() => undefined);
    return queuedClose;
  }, []);

  /** Cancels a pending scheduled retry without touching the attempt count. */
  const clearAutoRetry = useCallback(() => {
    if (autoRetryTimerRef.current !== null) {
      clearTimeout(autoRetryTimerRef.current);
      autoRetryTimerRef.current = null;
    }
  }, []);

  /** Cancels a pending retry and forgets prior attempts: End, reset,
   * takeover, and disposal all give up on the current backoff sequence. */
  const resetAutoRetry = useCallback(() => {
    clearAutoRetry();
    autoRetryAttemptRef.current = 0;
  }, [clearAutoRetry]);

  /** Schedules the next bounded automatic reconnect via the same recovery
   * path as a manual click. Returns false once the backoff is exhausted, at
   * which point the manual reconnect control should appear. Idempotent: a
   * device-loss failure that fires both "error" and "replace" for the same
   * underlying cause schedules only once. */
  const scheduleAutoRetry = useCallback((): boolean => {
    if (autoRetryTimerRef.current !== null) return true;
    const attempt = autoRetryAttemptRef.current;
    if (attempt >= AUTO_RECONNECT_DELAYS_MS.length) return false;
    autoRetryAttemptRef.current = attempt + 1;
    autoRetryTimerRef.current = setTimeout(() => {
      autoRetryTimerRef.current = null;
      void reconnectAudioRef.current();
    }, AUTO_RECONNECT_DELAYS_MS[attempt]);
    return true;
  }, []);

  const handleEvent = useCallback(
    (event: VoiceConnectionEvent) => {
      if (event.type === "connecting") {
        setState((current) => ({
          ...current,
          errorMessage: null,
          localConnection: "connecting",
          needsReconnect: false,
        }));
      } else if (event.type === "ready") {
        setState((current) => ({
          ...current,
          localConnection: "connecting",
          peerConnection: event.peerConnection,
        }));
      } else if (event.type === "live") {
        resetAutoRetry();
        setState((current) => ({
          ...current,
          localConnection: "live",
          muted: false,
          needsReconnect: false,
        }));
      } else if (event.type === "peer.state") {
        setState((current) => ({
          ...current,
          peerConnection: event.connection,
          peerMuted: event.muted,
        }));
      } else if (event.type === "transcript") {
        const { transcript } = event;
        const authorRole = transcript.role === "caller" ? "end_user" : "human_agent";
        setState((current) => {
          const draft: ProvisionalTranscriptTurn = {
            authorRole,
            final: transcript.type === "transcript.provisional-final",
            messageId: transcript.transcriptId,
            text: transcript.text,
          };
          // Settle by server identity (transcriptId), never by text: repeated
          // speech from the same speaker is a valid new turn.
          const index = current.provisionalTranscripts.findIndex(
            (turn) => turn.authorRole === authorRole,
          );
          const provisionalTranscripts = [...current.provisionalTranscripts];
          if (index < 0) provisionalTranscripts.push(draft);
          else provisionalTranscripts[index] = draft;
          return { ...current, provisionalTranscripts };
        });
      } else if (event.type === "degraded") {
        setState((current) => ({ ...current, degradedMessage: event.message }));
      } else if (event.type === "playback.blocked") {
        setState((current) => ({ ...current, playbackBlocked: true }));
      } else if (event.type === "error") {
        const scheduled = event.retryable ? scheduleAutoRetry() : false;
        if (!event.retryable) resetAutoRetry();
        void closeCurrent(true);
        setState((current) => ({
          ...current,
          errorMessage: event.message,
          localConnection: "reconnecting",
          needsReconnect: event.retryable ? !scheduled : false,
          provisionalTranscripts: [],
        }));
      } else if (event.type === "replace") {
        // Every paired replace reason (backpressure, device, liveness, the
        // periodic scheduled refresh) recovers the same way; device loss
        // additionally emits its own retryable "error" for the same
        // failure, which scheduleAutoRetry's idempotency guard absorbs.
        const scheduled = scheduleAutoRetry();
        void closeCurrent(true);
        setState((current) => ({
          ...current,
          localConnection: "reconnecting",
          needsReconnect: !scheduled,
          provisionalTranscripts: [],
        }));
      } else if (event.type === "terminal") {
        resetAutoRetry();
        void closeCurrent(true);
      }
    },
    [closeCurrent, resetAutoRetry, scheduleAutoRetry],
  );

  const connectResources = useCallback(
    (resources: VoiceResourcePort) => {
      if (
        !call ||
        call.modality !== "voice" ||
        controllerEpoch === undefined ||
        !replayReady ||
        terminal(call)
      ) {
        return false;
      }
      resourcesRef.current = resources;
      const connection = new VoiceMediaConnection({
        callId: call.callId,
        clientVersion: "0.1.0",
        controllerEpoch,
        controllerId,
        lastSequence: latestSequence,
        mediaSessionId: createMediaSessionId(),
        onEvent: handleEvent,
        resources,
        role,
      });
      connectionRef.current = connection;
      connection.connect();
      if (call.state === "active") connection.markCallActive();
      if (call.state === "reconnecting") connection.pauseForReconnect();
      return true;
    },
    [call, controllerEpoch, controllerId, handleEvent, latestSequence, replayReady, role],
  );

  useEffect(() => {
    const previous = ownershipIdentityRef.current;
    if (previous !== null && (previous.callId !== callId || previous.role !== role)) {
      reconnectAttemptRef.current += 1;
      resetAutoRetry();
      void closeCurrent(true);
      if (previous.callId) void disposePreparedVoiceMedia(previous.callId, previous.role);
    }
    ownershipIdentityRef.current = { callId, role };
    const version = ownershipVersionRef.current + 1;
    ownershipVersionRef.current = version;
    return () => {
      queueMicrotask(() => {
        if (ownershipVersionRef.current !== version) return;
        reconnectAttemptRef.current += 1;
        resetAutoRetry();
        void closeCurrent(true);
        if (callId) void disposePreparedVoiceMedia(callId, role);
      });
    };
  }, [callId, closeCurrent, resetAutoRetry, role]);

  useEffect(() => {
    if (!voice || !callId || terminal(call)) {
      reconnectAttemptRef.current += 1;
      resetAutoRetry();
      void closeCurrent(true);
      if (callId) void disposePreparedVoiceMedia(callId, role);
      setState(defaultState);
      return;
    }
    if (connectionRef.current || !replayReady) return;
    const resources = resourcesRef.current ?? takePreparedVoiceMedia(callId, role);
    if (resources && connectResources(resources)) {
      return;
    }
    if (!resources) {
      setState((current) => ({
        ...current,
        localConnection: "reconnecting",
        needsReconnect: true,
      }));
    }
  }, [call, callId, closeCurrent, connectResources, replayReady, resetAutoRetry, role, voice]);

  useEffect(() => {
    const connection = connectionRef.current;
    if (!connection || !call) return;
    if (call.state === "active") connection.markCallActive();
    if (call.state === "reconnecting") connection.pauseForReconnect();
  }, [call?.state]);

  const reconnectAudio = useCallback(async () => {
    if (!voice || !call || !replayReady || controllerEpoch === undefined) return;
    const attempt = reconnectAttemptRef.current + 1;
    reconnectAttemptRef.current = attempt;
    await closeCurrent(true);
    if (attempt !== reconnectAttemptRef.current) return;
    setState((current) => ({ ...current, errorMessage: null, needsReconnect: false }));
    let resources: VoiceResourcePort | null = null;
    try {
      resources = await preflightVoiceMedia();
      if (attempt !== reconnectAttemptRef.current) {
        await resources.close();
        return;
      }
      if (!connectResources(resources)) await resources.close();
    } catch (error) {
      await resources?.close();
      setState((current) => ({
        ...current,
        errorMessage:
          error instanceof Error
            ? error.message
            : "Microphone access is required for a voice call.",
        needsReconnect: true,
      }));
    }
  }, [call, closeCurrent, connectResources, controllerEpoch, replayReady, voice]);
  // A scheduled auto-retry calls through this ref so it always reaches the
  // latest reconnectAudio closure without becoming a dependency of the
  // scheduler itself (which must stay stable across renders).
  reconnectAudioRef.current = reconnectAudio;

  const enableAudio = useCallback(async () => {
    try {
      await connectionRef.current?.resumePlayback();
      setState((current) => ({ ...current, playbackBlocked: false }));
    } catch {
      setState((current) => ({ ...current, playbackBlocked: true }));
    }
  }, []);

  const toggleMute = useCallback(() => {
    const next = !state.muted;
    connectionRef.current?.setMuted(next);
    setState((current) => ({ ...current, muted: next }));
  }, [state.muted]);

  return useMemo(
    () => ({
      active: voice,
      enableAudio,
      reconnectAudio,
      state,
      toggleMute,
    }),
    [enableAudio, reconnectAudio, state, toggleMute, voice],
  );
}
