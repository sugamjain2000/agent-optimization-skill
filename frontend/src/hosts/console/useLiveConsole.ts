import {
  HeadlessCompanionClient,
  type ClientTransportConfig,
  type CompanionClientState,
  type CompanionEnvelopeV1,
  type SuggestionFeedbackReason,
} from "@gecx/companion-kit";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { useDemoCallerTurns, useTranslationSync } from "../../api/translationSync";
import type { CockpitActions } from "../../cockpit/CockpitGrid";
import type { CallerTurnItem } from "../../media/callerTurnPlayback";
import { usePresenterVoiceCall } from "../../media/usePresenterVoiceCall";
import type { VoiceResourcePort } from "../../media/VoiceMediaResources";
import { foldChrome, type ChromeView } from "../../state/conversationState";
import {
  createPresenterAccessClient,
  createPresenterActionId,
  getStablePresenterControllerId,
  PresenterApiError,
  type PresenterAccessClient,
  type PresenterAudioTransport,
  type PresenterAuthority,
  type PresenterCallResponse,
  type PresenterMessageRequest,
} from "./presenterApi";
import {
  readConsoleCapabilities,
  type ReadinessFetcher,
} from "./presenterReadiness";
import { surfaceFlags, type SurfaceFlags } from "../replay/surfaceFlags";
import { usePresenterSession, type PresenterSessionPhase } from "./usePresenterSession";

const KIT_BASE = "/api/demo/presenter/kit";
const REPLAY_LIMIT = 200;
const MAX_REPLAY_PAGES = 10;
const MAX_HOST_EVENTS = 500;

type KitClientFactory = (config: ClientTransportConfig) => HeadlessCompanionClient;

interface PendingMessage {
  callId: string;
  messageId: string;
  authorRole: "end_user" | "human_agent";
  text: string;
  idempotencyKey: string;
  usedSuggestionId?: string | undefined;
}

interface MessageQueue {
  callId: string | null;
  items: PendingMessage[];
  processing: boolean;
}

type PendingLifecycle =
  | {
    action: "start";
    idempotencyKey: string;
    modality: "chat" | "voice";
    audioTransport?: PresenterAudioTransport | undefined;
  }
  | { action: "end"; callId: string; idempotencyKey: string }
  | { action: "reset"; callId: string; idempotencyKey: string };

type PendingAssist =
  | { action: "inquiry"; callId: string; text: string; idempotencyKey: string }
  | { action: "summary"; callId: string; idempotencyKey: string };

type RetryKind = "lifecycle" | "message" | "assist";

export interface LiveConsole {
  phase: PresenterSessionPhase;
  call: PresenterCallResponse | null;
  chrome: ChromeView;
  assist: CompanionClientState;
  client: HeadlessCompanionClient;
  actions: CockpitActions;
  notice: string | null;
  replayReady: boolean;
  summaryAuthority: boolean;
  starting: boolean;
  selectedModality: "chat" | "voice";
  setSelectedModality(modality: "chat" | "voice"): void;
  /** The surface's mount-time composition flags (spec: uim-connector-transport). */
  surface: SurfaceFlags;
  /** The transport the next voice call starts with; only meaningful when the
   * surface exposes the runtime chooser — a pinned surface derives it. */
  selectedTransport: PresenterAudioTransport;
  setSelectedTransport(transport: PresenterAudioTransport): void;
  telephonyAvailable: boolean;
  pairedAvailable: boolean;
  voice: ReturnType<typeof usePresenterVoiceCall>;
  /** Whether the voice modality can start a call on this surface: the resolved
   * transport must have its runtime capability (mic legs or the phone leg). */
  voiceAvailable: boolean;
  retryPending: (() => void) | null;
  takeOver(): Promise<void>;
  retryBootstrap(): Promise<void>;
  clearNotice(): void;
  /** Controller authority on the admitted presenter session; null while the
   *  session bootstraps. The UIM token route requires it. */
  authority: PresenterAuthority | null;
  callerTurns?: ReadonlyArray<string | CallerTurnItem> | undefined;
  translationCapable?: boolean | undefined;
  translationActive?: boolean | undefined;
  customerLanguage?: string | undefined;
  toggleTranslation?: ((enabled: boolean) => void) | undefined;
}

interface LiveConsoleOptions {
  accessClient?: PresenterAccessClient | undefined;
  kitClientFactory?: KitClientFactory | undefined;
  presenterReadinessFetch?: ReadinessFetcher | undefined;
  presenterVoicePrepareResources?: (() => Promise<VoiceResourcePort>) | undefined;
  presenterVoicePermissionTimeoutMs?: number | undefined;
  renewalMs?: number | undefined;
  /** Composition override; defaults to the stamped `surfaceFlags()` read. */
  surface?: SurfaceFlags | undefined;
}

function defaultKitFactory(config: ClientTransportConfig): HeadlessCompanionClient {
  return new HeadlessCompanionClient(config);
}

function safeMessage(error: unknown): string {
  if (error instanceof Error && error.message.length > 0) return error.message;
  return "The protected presenter action could not be completed.";
}

function outcomeMayBeUnknown(error: unknown): boolean {
  if (!(error instanceof PresenterApiError)) return true;
  return error.status === 0 || (error.status >= 500 && error.status !== 502);
}

function isReplayGap(error: unknown): boolean {
  return error instanceof PresenterApiError && error.code === "EVENT_REPLAY_GAP";
}

function withCallStage(
  chrome: ChromeView,
  call: PresenterCallResponse | null,
  presenterVoiceReady = false,
): ChromeView {
  if (
    presenterVoiceReady
    && call?.modality === "voice"
    && (call.state === "connecting" || call.state === "reconnecting")
    && (chrome.stage === null || chrome.stage === "starting")
  ) {
    return {
      ...chrome,
      stage: "active_voice",
      modality: "voice",
      failureCode: null,
    };
  }
  if (call === null || chrome.stage !== null) return chrome;
  const stage = call.state === "active"
    ? call.modality === "voice" ? "active_voice" : "active_text"
    : call.state === "reconnecting"
      ? call.modality === "voice" ? "starting" : "active_text"
    : call.state === "complete" ? "ended"
      : call.state === "failed" ? "failed"
        : call.state === "connecting" ? "starting"
          : null;
  return {
    ...chrome,
    stage,
    modality: call.modality === "voice" ? "voice" : "text",
    failureCode: call.failureCode ?? null,
  };
}

function protectedKitConfig(
  conversationId: string,
  authorityRef: React.RefObject<PresenterAuthority | null>,
  callRef: React.RefObject<PresenterCallResponse | null>,
  onEnvelope: (event: CompanionEnvelopeV1) => void,
  onError: (error: Error) => void,
): ClientTransportConfig {
  return {
    baseUrl: KIT_BASE,
    origin: () => window.location.origin,
    conversationId,
    transport: "sse",
    withCredentials: true,
    controllerHeaders: {
      controllerId: "X-Presenter-Controller-ID",
      controllerEpoch: "X-Presenter-Controller-Epoch",
    },
    requestContext: () => {
      const authority = authorityRef.current;
      return authority === null
        ? {}
        : {
          controllerId: authority.controllerId,
          controllerEpoch: authority.epoch,
        };
    },
    onEnvelope,
    onError: (error) => {
      if (callRef.current?.state === "complete") return;
      onError(error);
    },
  };
}

export function useLiveConsole(options: LiveConsoleOptions = {}): LiveConsole {
  const [accessClient] = useState<PresenterAccessClient>(() => options.accessClient
    ?? createPresenterAccessClient({ controllerId: getStablePresenterControllerId() }));
  const [kitClientFactory] = useState<KitClientFactory>(() =>
    options.kitClientFactory ?? defaultKitFactory);
  const [presenterReadinessFetch] = useState<ReadinessFetcher | undefined>(() =>
    options.presenterReadinessFetch);
  const presenter = usePresenterSession(accessClient, { renewalMs: options.renewalMs });
  const authorityRef = useRef<PresenterAuthority | null>(presenter.authority);
  authorityRef.current = presenter.authority;
  const [events, setEvents] = useState<CompanionEnvelopeV1[]>([]);
  const [assist, setAssist] = useState<CompanionClientState>(() =>
    new HeadlessCompanionClient({
      baseUrl: KIT_BASE,
      conversationId: "presenter-idle",
      transport: "sse",
    }).state);
  const [replyDraft, setReplyDraft] = useState<{ callId: string; text: string; nonce: string; suggestionId?: string | undefined }>();
  const [notice, setNotice] = useState<string | null>(null);
  const [replayCompleteCallId, setReplayCompleteCallId] = useState<string | null>(null);
  const [replayReadyCallId, setReplayReadyCallId] = useState<string | null>(null);
  const [retryKind, setRetryKind] = useState<RetryKind | null>(null);
  const [lifecyclePending, setLifecyclePending] = useState(false);
  const [selectedModality, setSelectedModality] = useState<"chat" | "voice">("chat");
  const [surface] = useState<SurfaceFlags>(() => options.surface ?? surfaceFlags());
  const [selectedTransport, setSelectedTransport] = useState<PresenterAudioTransport>("browser_microphone");
  const callerTurns = useDemoCallerTurns();
  const [capabilities, setCapabilities] = useState({
    pairedRuntime: false,
    presenterVoice: false,
    telephony: false,
  });
  const capabilitiesRef = useRef(capabilities);
  const selectedModalityRef = useRef<"chat" | "voice">("chat");
  const selectedTransportRef = useRef<PresenterAudioTransport>("browser_microphone");
  const cursorRef = useRef(0);
  const replayInFlightRef = useRef<{
    callId: string;
    operation: Promise<CompanionEnvelopeV1[]>;
  } | null>(null);
  const messageQueueRef = useRef<MessageQueue>({ callId: null, items: [], processing: false });
  const pendingLifecycleRef = useRef<PendingLifecycle | null>(null);
  const pendingAssistRef = useRef<PendingAssist | null>(null);
  const mountedRef = useRef(false);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  useEffect(() => {
    let current = true;
    void readConsoleCapabilities(presenterReadinessFetch).then((readiness) => {
      if (!current || !mountedRef.current) return;
      capabilitiesRef.current = readiness;
      setCapabilities(readiness);
    });
    return () => {
      current = false;
    };
  }, [presenterReadinessFetch]);

  useEffect(() => {
    authorityRef.current = presenter.authority;
  }, [presenter.authority]);

  const appendEvents = useCallback((incoming: CompanionEnvelopeV1[]) => {
    if (!mountedRef.current || incoming.length === 0) return;
    setEvents((current) => {
      const byId = new Map(current.map((event) => [event.eventId, event]));
      for (const event of incoming) byId.set(event.eventId, event);
      return [...byId.values()]
        .sort((left, right) => left.sequence - right.sequence)
        .slice(-MAX_HOST_EVENTS);
    });
  }, []);

  const callId = presenter.phase === "ready" ? presenter.call?.callId ?? null : null;
  const hasAuthority = presenter.authority !== null;
  const isCallEnded = presenter.call?.state === "complete";
  const isCallEndedRef = useRef(isCallEnded);
  isCallEndedRef.current = isCallEnded;
  const callRef = useRef<PresenterCallResponse | null>(presenter.call);
  callRef.current = presenter.call;
  const activeCallIdRef = useRef<string | null>(callId);
  activeCallIdRef.current = callId;
  const previousCallIdRef = useRef<string | null>(callId);
  const client = useMemo(() => kitClientFactory(protectedKitConfig(
    callId ?? "presenter-idle",
    authorityRef,
    callRef,
    (event) => {
      if (
        activeCallIdRef.current === event.conversationId
        && event.conversationId === callId
      ) {
        appendEvents([event]);
      }
    },
    (error) => {
      if (mountedRef.current) setNotice(safeMessage(error));
    },
  )), [appendEvents, callId, kitClientFactory]);

  useEffect(() => {
    setAssist(client.state);
    return client.subscribe(setAssist);
  }, [client]);

  useEffect(() => {
    if (previousCallIdRef.current === callId) return;
    previousCallIdRef.current = callId;
    messageQueueRef.current = { callId, items: [], processing: false };
    pendingAssistRef.current = null;
    setRetryKind(null);
  }, [callId]);

  const replay = useCallback((activeClient: HeadlessCompanionClient): Promise<CompanionEnvelopeV1[]> => {
    const activeCallId = presenter.call?.callId;
    if (activeCallId === undefined) return Promise.resolve([]);
    if (replayInFlightRef.current?.callId === activeCallId) {
      return replayInFlightRef.current.operation;
    }
    const operation = (async () => {
      const recovered: CompanionEnvelopeV1[] = [];
      let complete = false;
      for (let pageNumber = 0; pageNumber < MAX_REPLAY_PAGES; pageNumber += 1) {
        if (activeCallIdRef.current !== activeCallId) return recovered;
        const authority = authorityRef.current;
        if (authority === null) throw new Error("Presenter controller authority is unavailable.");
        const page = await accessClient.getEvents(
          activeCallId,
          authority,
          cursorRef.current,
          REPLAY_LIMIT,
        );
        if (activeCallIdRef.current !== activeCallId) return recovered;
        recovered.push(...page.events);
        appendEvents(page.events);
        for (const event of page.events) activeClient.ingestEnvelope(event);
        cursorRef.current = page.nextSequence;
        if (page.replayComplete) {
          complete = true;
          break;
        }
      }
      if (!complete) {
        throw new Error("Conversation history is too large to recover in this browser.");
      }
      return recovered;
    })().finally(() => {
      if (replayInFlightRef.current?.operation === operation) replayInFlightRef.current = null;
    });
    replayInFlightRef.current = { callId: activeCallId, operation };
    return operation;
  }, [accessClient, appendEvents, presenter.call?.callId]);

  useEffect(() => {
    if (callId === null || !hasAuthority) {
      setEvents([]);
      cursorRef.current = 0;
      setReplayCompleteCallId(null);
      setReplayReadyCallId(null);
      return () => client.disconnect();
    }
    let active = true;
    setEvents([]);
    cursorRef.current = 0;
    setReplayCompleteCallId(null);
    setReplayReadyCallId(null);
    void (async () => {
      try {
        await replay(client);
        if (!active || activeCallIdRef.current !== callId) return;
        setReplayCompleteCallId(callId);
        if (callRef.current?.state !== "complete") {
          await client.connect();
        }
      } catch (error) {
        if (active) setNotice(safeMessage(error));
      }
    })();
    return () => {
      active = false;
      client.disconnect();
    };
  }, [callId, client, hasAuthority, replay]);

  useEffect(() => {
    if (presenter.call?.state === "complete") {
      client.disconnect();
    }
  }, [client, presenter.call?.state]);

  useEffect(() => {
    if (
      callId !== null
      && replayCompleteCallId === callId
      && assist.isStreaming
    ) {
      setReplayReadyCallId(callId);
      return;
    }
    setReplayReadyCallId(null);
  }, [assist.isStreaming, callId, replayCompleteCallId]);

  const voice = usePresenterVoiceCall({
    authority: presenter.authority,
    call: presenter.call,
    latestSequence: Math.max(cursorRef.current, assist.lastSequence),
    // Protected replay orders the media hello cursor. Kit streaming is a
    // separate barrier for Kit-backed actions and must not deadlock media.
    replayReady: callId !== null && replayCompleteCallId === callId,
    prepareResources: options.presenterVoicePrepareResources,
    permissionTimeoutMs: options.presenterVoicePermissionTimeoutMs,
  });
  // The surface pins one transport or exposes the runtime chooser; the
  // resolved transport must also have its runtime capability for the voice
  // modality to be startable on this host.
  const startTransport = useCallback((): PresenterAudioTransport => {
    if (surface.transport === "chooser") return selectedTransportRef.current;
    return surface.transport === "phone" ? "twilio_phone" : "browser_microphone";
  }, [surface.transport]);

  const voiceSelectable = useCallback(() => {
    const caps = capabilitiesRef.current;
    switch (surface.transport) {
      case "paired":
        // A paired-browser call belongs to the paired room, not this host.
        return false;
      case "phone":
        return caps.telephony;
      case "browser":
        return caps.presenterVoice;
      default:
        return caps.presenterVoice || caps.telephony;
    }
  }, [surface.transport]);
  const voiceAvailable = voiceSelectable();

  const selectModality = useCallback((modality: "chat" | "voice") => {
    if (
      voice.preparing
      || presenter.call !== null
      || (modality === "voice" && !voiceSelectable())
    ) return;
    selectedModalityRef.current = modality;
    setSelectedModality(modality);
  }, [presenter.call, voice.preparing, voiceSelectable]);

  const selectTransport = useCallback((transport: PresenterAudioTransport) => {
    if (
      surface.transport !== "chooser"
      || voice.preparing
      || presenter.call !== null
      || pendingLifecycleRef.current !== null
    ) return;
    selectedTransportRef.current = transport;
    setSelectedTransport(transport);
  }, [presenter.call, surface.transport, voice.preparing]);

  const ingestMutationEvent = useCallback((event: CompanionEnvelopeV1) => {
    appendEvents([event]);
    cursorRef.current = Math.max(cursorRef.current, event.sequence);
    client.ingestEnvelope(event);
  }, [appendEvents, client]);

  const clearRetry = useCallback((kind: RetryKind) => {
    setRetryKind((current) => current === kind ? null : current);
  }, []);

  const runLifecycle = useCallback(async (pending: PendingLifecycle) => {
    const authority = authorityRef.current;
    if (authority === null) return;
    setLifecyclePending(true);
    try {
      if (pending.action === "start") {
        presenter.updateCall(await accessClient.startCall(
          pending.modality,
          authority,
          pending.idempotencyKey,
          pending.audioTransport,
        ));
      } else if (pending.action === "end") {
        presenter.updateCall(await accessClient.endCall(pending.callId, authority, pending.idempotencyKey));
      } else {
        await accessClient.resetCall(pending.callId, authority, pending.idempotencyKey);
        presenter.updateCall(null);
      }
      pendingLifecycleRef.current = null;
      clearRetry("lifecycle");
      if (mountedRef.current) setNotice(null);
    } catch (error) {
      if (outcomeMayBeUnknown(error)) {
        try {
          const recovered = await accessClient.getCurrentCall(authority);
          if (pending.action === "start" && recovered !== null) {
            presenter.updateCall(recovered);
            pendingLifecycleRef.current = null;
            clearRetry("lifecycle");
            return;
          }
          if (pending.action === "reset" && recovered === null) {
            presenter.updateCall(null);
            pendingLifecycleRef.current = null;
            clearRetry("lifecycle");
            return;
          }
          if (pending.action === "end" && recovered?.state === "complete") {
            presenter.updateCall(recovered);
            pendingLifecycleRef.current = null;
            clearRetry("lifecycle");
            return;
          }
        } catch {
          // The original stable mutation remains the only safe retry.
        }
        setRetryKind("lifecycle");
      } else {
        pendingLifecycleRef.current = null;
        clearRetry("lifecycle");
        if (
          pending.action === "start"
          && pending.modality === "voice"
          && pending.audioTransport !== "twilio_phone"
        ) {
          void voice.abandonPreparedVoice();
        }
      }
      if (mountedRef.current) setNotice(safeMessage(error));
    } finally {
      if (mountedRef.current) setLifecyclePending(false);
    }
  }, [accessClient, clearRetry, presenter, voice]);

  const start = useCallback(() => {
    if (presenter.call !== null || pendingLifecycleRef.current !== null) return;
    void (async () => {
      const requestedModality = selectedModalityRef.current;
      const requestedTransport = requestedModality === "voice" ? startTransport() : undefined;
      const requestedAuthority = authorityRef.current;
      if (requestedAuthority === null) return;
      if (requestedModality === "voice") {
        if (!voiceSelectable() || requestedTransport === undefined) return;
        const ready = requestedTransport === "browser_microphone"
          ? capabilitiesRef.current.presenterVoice
          : capabilitiesRef.current.telephony;
        if (!ready) return;
        // Only the browser microphone needs local media prepared; the phone
        // leg's audio arrives through the armed Twilio device.
        if (requestedTransport === "browser_microphone" && !(await voice.prepareVoice())) return;
      }
      if (
        selectedModalityRef.current !== requestedModality
        || (surface.transport === "chooser"
          && requestedTransport !== undefined
          && selectedTransportRef.current !== requestedTransport)
      ) {
        if (requestedModality === "voice" && requestedTransport === "browser_microphone") {
          await voice.abandonPreparedVoice();
        }
        return;
      }
      if (activeCallIdRef.current !== null || pendingLifecycleRef.current !== null) return;
      const currentAuthority = authorityRef.current;
      if (
        !mountedRef.current
        || currentAuthority === null
        || currentAuthority.controllerId !== requestedAuthority.controllerId
        || currentAuthority.epoch !== requestedAuthority.epoch
      ) return;
      const pending: PendingLifecycle = {
        action: "start",
        idempotencyKey: createPresenterActionId("start"),
        modality: requestedModality,
        audioTransport: requestedTransport,
      };
      pendingLifecycleRef.current = pending;
      await runLifecycle(pending);
    })();
  }, [presenter.call, runLifecycle, startTransport, voice, voiceSelectable]);

  const end = useCallback(() => {
    const activeCall = presenter.call;
    if (activeCall === null || pendingLifecycleRef.current !== null) return;
    voice.endSpeak();
    const pending: PendingLifecycle = {
      action: "end",
      callId: activeCall.callId,
      idempotencyKey: createPresenterActionId("end"),
    };
    pendingLifecycleRef.current = pending;
    void runLifecycle(pending);
  }, [presenter.call, runLifecycle, voice]);

  const reset = useCallback(() => {
    const activeCall = presenter.call;
    if (activeCall === null || pendingLifecycleRef.current !== null) return;
    voice.endSpeak();
    if (["complete", "failed", "declined", "expired"].includes(activeCall.state)) {
      presenter.updateCall(null);
      setNotice(null);
      return;
    }
    const pending: PendingLifecycle = {
      action: "reset",
      callId: activeCall.callId,
      idempotencyKey: createPresenterActionId("reset"),
    };
    pendingLifecycleRef.current = pending;
    void runLifecycle(pending);
  }, [presenter.call, runLifecycle, voice]);

  const runMessage = useCallback(async (pending: PendingMessage): Promise<boolean> => {
    const authority = authorityRef.current;
    if (authority === null || activeCallIdRef.current !== pending.callId) return true;
    const request: PresenterMessageRequest = {
      messageId: pending.messageId,
      authorRole: pending.authorRole,
      text: pending.text,
      idempotencyKey: pending.idempotencyKey,
      lastSequence: Math.max(cursorRef.current, client.state.lastSequence),
    };
    let attempts = 0;
    const maxRetries = 1;

    while (true) {
      try {
        const event = await accessClient.sendMessage(pending.callId, authority, request);
        if (activeCallIdRef.current !== pending.callId) return true;
        ingestMutationEvent(event);
        clearRetry("message");
        if (pending.usedSuggestionId) {
          await client.markSuggestionUsed(pending.usedSuggestionId, pending.text);
        }
        if (mountedRef.current) setNotice(null);
        return true;
      } catch (error) {
        if (isReplayGap(error)) {
          try {
            await replay(client);
          } catch {
            // Keep the original mutation identity available for retry.
          }
          setRetryKind("message");
          if (mountedRef.current) {
            setNotice("Conversation history changed. Retry the message with its original identity.");
          }
          return false;
        }

        if (error instanceof PresenterApiError && error.status === 503 && attempts < maxRetries) {
          attempts += 1;
          request.lastSequence = Math.max(cursorRef.current, client.state.lastSequence);
          continue;
        }

        try {
          await replay(client);
        } catch {
          // Preserve the original identity for the explicit retry.
        }

        if (outcomeMayBeUnknown(error)) {
          setRetryKind("message");
        } else {
          clearRetry("message");
        }
        if (mountedRef.current) setNotice(safeMessage(error));
        return !outcomeMayBeUnknown(error);
      }
    }
  }, [accessClient, clearRetry, client, ingestMutationEvent, replay]);

  const drainMessages = useCallback(async () => {
    const queue = messageQueueRef.current;
    if (queue.processing || queue.callId === null || queue.callId !== activeCallIdRef.current) return;
    queue.processing = true;
    try {
      while (
        messageQueueRef.current === queue
        && queue.callId === activeCallIdRef.current
        && queue.items.length > 0
      ) {
        const pending = queue.items[0];
        if (!pending) break;
        const complete = await runMessage(pending);
        if (messageQueueRef.current !== queue || queue.callId !== activeCallIdRef.current) return;
        if (!complete) return;
        if (queue.items[0] === pending) queue.items.shift();
      }
    } finally {
      queue.processing = false;
    }
  }, [runMessage]);

  const queueMessage = useCallback((
    authorRole: "end_user" | "human_agent",
    text: string,
    usedSuggestionId?: string,
  ) => {
    if (retryKind === "message") {
      setNotice("Retry the previous message before sending another.");
      return false;
    }
    const idempotencyKey = createPresenterActionId("message");
    const activeCallId = activeCallIdRef.current;
    if (activeCallId === null) return false;
    let queue = messageQueueRef.current;
    if (queue.callId !== activeCallId) {
      queue = { callId: activeCallId, items: [], processing: false };
      messageQueueRef.current = queue;
    }
    const pending: PendingMessage = {
      callId: activeCallId,
      authorRole,
      text,
      idempotencyKey,
      messageId: `message_${idempotencyKey.slice("message_".length)}`,
      usedSuggestionId,
    };
    queue.items.push(pending);
    void drainMessages();
    return true;
  }, [drainMessages, retryKind]);

  const summaryAuthority = callId !== null
    && replayCompleteCallId === callId
    && hasAuthority
    && (presenter.call?.state === "active" || presenter.call?.state === "complete");
  const liveReady = callId !== null && replayReadyCallId === callId && !isCallEnded;

  const pollSummaryOutcome = useCallback(async (
    targetCallId: string,
    operationId: string,
    activeClient: HeadlessCompanionClient,
  ) => {
    const startTime = Date.now();
    const SUMMARY_POLL_TIMEOUT_MS = 120_000;
    const POLL_INTERVAL_MS = 500;

    while (mountedRef.current && activeCallIdRef.current === targetCallId) {
      const authority = authorityRef.current;
      if (authority === null) break;

      try {
        const page = await accessClient.getEvents(
          targetCallId,
          authority,
          cursorRef.current,
          REPLAY_LIMIT,
        );
        if (!mountedRef.current || activeCallIdRef.current !== targetCallId) break;
        if (page.events.length > 0) {
          appendEvents(page.events);
          cursorRef.current = Math.max(cursorRef.current, page.nextSequence);
          for (const event of page.events) activeClient.ingestEnvelope(event);
        }

        const opState = activeClient.state.operations[operationId]?.state;
        if (activeClient.state.summary !== undefined || opState === "failed") {
          break;
        }
        if (page.replayComplete && opState === "completed" && page.events.length === 0) {
          break;
        }
      } catch {
        // Transient error during poll: continue until deadline or terminal
      }

      if (Date.now() - startTime >= SUMMARY_POLL_TIMEOUT_MS) {
        break;
      }

      await new Promise((resolve) => setTimeout(resolve, POLL_INTERVAL_MS));
    }
  }, [accessClient, appendEvents]);

  const runAssist = useCallback(async (pending: PendingAssist) => {
    if (activeCallIdRef.current !== pending.callId) return;
    try {
      if (pending.action === "inquiry") {
        await client.ask(pending.text, {
          inquiryId: pending.idempotencyKey,
          idempotencyKey: pending.idempotencyKey,
        });
      } else {
        await client.generateSummary(undefined, { idempotencyKey: pending.idempotencyKey });
        if (isCallEndedRef.current || !client.state.isStreaming) {
          await pollSummaryOutcome(pending.callId, pending.idempotencyKey, client);
        }
      }
      pendingAssistRef.current = null;
      clearRetry("assist");
      if (mountedRef.current) setNotice(null);
    } catch (error) {
      if (outcomeMayBeUnknown(error)) {
        setRetryKind("assist");
      } else {
        pendingAssistRef.current = null;
        clearRetry("assist");
      }
      if (mountedRef.current) setNotice(safeMessage(error));
      throw error;
    }
  }, [clearRetry, client, pollSummaryOutcome]);

  const actions = useMemo<CockpitActions>(() => ({
    replyDraft: replyDraft?.callId === callId ? replyDraft : undefined,
    onStart: presenter.phase === "ready" && !lifecyclePending && !voice.preparing ? start : undefined,
    onEnd: presenter.phase === "ready" && !lifecyclePending ? end : undefined,
    onReset: presenter.phase === "ready" && !lifecyclePending ? reset : undefined,
    // Human turns use the protected presenter message route. They require
    // replay ordering, but must not deadlock on the separate Companion Kit
    // SSE channel when provider push is intentionally disabled.
    onSendTurn: replayCompleteCallId !== callId || callId === null || isCallEnded
      ? undefined
      : (authorRole, text) => {
        const suggestionId = authorRole === "human_agent" && replyDraft?.callId === callId ? replyDraft.suggestionId : undefined;
        const accepted = queueMessage(authorRole, text, suggestionId);
        if (accepted && authorRole === "human_agent") setReplyDraft(undefined);
        return accepted;
      },
    onAsk: !liveReady
      ? undefined
      : (question) => {
        if (pendingAssistRef.current !== null) {
          setNotice("Retry the previous Agent Assist action before starting another.");
          return;
        }
        const pending: PendingAssist = {
          action: "inquiry",
          callId,
          text: question,
          idempotencyKey: createPresenterActionId("inquiry"),
        };
        pendingAssistRef.current = pending;
        void runAssist(pending).catch(() => undefined);
      },
    onGenerateSummary: !summaryAuthority
      ? undefined
      : () => {
        if (pendingAssistRef.current !== null) {
          setNotice("Retry the previous Agent Assist action before starting another.");
          return Promise.reject(new Error("Retry the previous Agent Assist action before starting another."));
        }
        const pending: PendingAssist = {
          action: "summary",
          callId: callId!,
          idempotencyKey: createPresenterActionId("summary"),
        };
        pendingAssistRef.current = pending;
        return runAssist(pending);
      },
    onUseReply: presenter.call?.modality !== "chat" || !liveReady
      ? undefined
      : (suggestionId, text) => setReplyDraft({ callId: callId!, suggestionId, text, nonce: crypto.randomUUID() }),
    onFeedback: !summaryAuthority ? undefined : (suggestionId, rating, reasonCode) => {
      void client.submitFeedback(
        suggestionId,
        rating,
        reasonCode as SuggestionFeedbackReason | undefined,
      ).catch((error: unknown) => {
        if (mountedRef.current) setNotice(safeMessage(error));
      });
    },
    onComment: !summaryAuthority ? undefined : (suggestionId, editedText) => {
      void client.submitFeedback(suggestionId, "UNHELPFUL", undefined, editedText)
        .catch((error: unknown) => {
          if (mountedRef.current) setNotice(safeMessage(error));
        });
    },
    onDecideGate: !liveReady ? undefined : (gateId, approved, overrides) => {
      return client.confirmGate(gateId, approved, overrides).catch((error: unknown) => {
        if (mountedRef.current) setNotice(safeMessage(error));
        throw error;
      });
    },
    onStartWorkflow: !liveReady ? undefined : (workflowId) => {
      return client.startWorkflow(workflowId).catch((error: unknown) => {
        if (mountedRef.current) setNotice(safeMessage(error));
        throw error;
      });
    },
    onCompleteStep: !liveReady ? undefined : (workflowId, stepId, variables) => {
      return client.completeStep(workflowId, stepId, variables).catch((error: unknown) => {
        if (mountedRef.current) setNotice(safeMessage(error));
        throw error;
      });
    },
    onRevertStep: !liveReady ? undefined : (workflowId, stepId) => {
      return client.revertStep(workflowId, stepId).catch((error: unknown) => {
        if (mountedRef.current) setNotice(safeMessage(error));
        throw error;
      });
    },
    onEditVariables: !liveReady ? undefined : (workflowId, stepId, variables) => {
      return client.editStepVariables(workflowId, stepId, variables).catch((error: unknown) => {
        if (mountedRef.current) setNotice(safeMessage(error));
        throw error;
      });
    },
    onExitWorkflow: !liveReady ? undefined : (workflowId) => {
      return client.exitWorkflow(workflowId).catch((error: unknown) => {
        if (mountedRef.current) setNotice(safeMessage(error));
        throw error;
      });
    },
  }), [callId, client, end, isCallEnded, lifecyclePending, liveReady, presenter.call?.modality, presenter.phase, queueMessage, replyDraft, replayCompleteCallId, reset, runAssist, start, summaryAuthority, voice.preparing]);

  const retryPending = useMemo<(() => void) | null>(() => {
    if (retryKind === "lifecycle" && pendingLifecycleRef.current !== null) {
      return () => void runLifecycle(pendingLifecycleRef.current!);
    }
    if (retryKind === "message" && messageQueueRef.current.items.length > 0) {
      return () => void drainMessages();
    }
    if (retryKind === "assist" && pendingAssistRef.current !== null) {
      return () => void runAssist(pendingAssistRef.current!).catch(() => undefined);
    }
    return null;
  }, [drainMessages, retryKind, runAssist, runLifecycle]);

  const chrome = useMemo(
    () => withCallStage(foldChrome(events), presenter.call, voice.state.ready),
    [events, presenter.call, voice.state.ready],
  );

  const hasTranslations = Object.keys(assist.translations ?? {}).length > 0;
  const activeTranslationCallId =
    callId !== null &&
    presenter.call !== null &&
    !["complete", "failed", "declined", "expired"].includes(presenter.call.state)
      ? callId
      : null;
  const {
    customerLanguage,
    translationOverride,
    translationActive,
    toggleTranslation,
  } = useTranslationSync({
    activeCallId: activeTranslationCallId,
    syncEnabled: true,
    hasTranslations,
  });
  const translationCapable = callId !== null || hasTranslations || translationOverride !== null;

  return {
    phase: presenter.phase,
    call: presenter.call,
    chrome,
    assist,
    client,
    actions,
    notice: notice ?? voice.state.errorMessage ?? presenter.notice,
    replayReady: liveReady,
    summaryAuthority,
    starting: voice.preparing || (lifecyclePending && pendingLifecycleRef.current?.action === "start"),
    selectedModality,
    setSelectedModality: selectModality,
    surface,
    selectedTransport,
    setSelectedTransport: selectTransport,
    telephonyAvailable: capabilities.telephony,
    pairedAvailable: capabilities.pairedRuntime,
    voice,
    voiceAvailable,
    retryPending,
    takeOver: presenter.takeOver,
    retryBootstrap: presenter.retry,
    clearNotice: () => setNotice(null),
    authority: presenter.authority,
    callerTurns,
    translationCapable,
    translationActive,
    customerLanguage,
    toggleTranslation,
  };
}
