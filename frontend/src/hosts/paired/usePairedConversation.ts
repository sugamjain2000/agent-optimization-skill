import {
  HeadlessCompanionClient,
  type ClientTransportConfig,
  type CompanionClientState,
  type CompanionEnvelopeV1,
  type SuggestionFeedbackReason,
} from "@gecx/companion-kit";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { useTranslationSync } from "../../api/translationSync";
import type { CockpitActions } from "../../cockpit/CockpitGrid";
import { foldAssist } from "../../state/companionState";
import { foldChrome, type ChromeView } from "../../state/conversationState";
import {
  createActionId,
  type CallResponse,
  type ControllerAuthority,
  type RoomAccessClient,
  type RoomRole,
  type SendMessageRequest,
} from "./roomApi";
import { isControlConflict } from "./useRoomEntry";

export type KitClientFactory = (config: ClientTransportConfig) => HeadlessCompanionClient;

interface ConversationNotice {
  code: string;
  message: string;
}

interface PendingMessage {
  text: string;
  messageId: string;
  idempotencyKey: string;
  usedSuggestionId?: string | undefined;
}

type PendingAssist =
  | { action: "inquiry"; text: string; idempotencyKey: string }
  | { action: "summary"; idempotencyKey: string };

interface PairedConversation {
  kitClient: HeadlessCompanionClient | null;
  assist: CompanionClientState;
  chrome: ChromeView;
  actions: CockpitActions;
  notice: ConversationNotice | null;
  replayReady: boolean;
  retryMessage: (() => void) | null;
  retryAssist: (() => void) | null;
  clearNotice(): void;
  translationCapable: boolean;
  translationActive: boolean;
  customerLanguage: string;
  toggleTranslation(enabled: boolean): void;
}

const KIT_BASE = "/api/v1/kit";
const REPLAY_LIMIT = 200;
const MAX_REPLAY_PAGES = 10;
const MAX_HOST_EVENTS = 500;
const CALLER_POLL_MS = 2_000;

function defaultKitFactory(config: ClientTransportConfig): HeadlessCompanionClient {
  return new HeadlessCompanionClient(config);
}

function safeNotice(error: unknown): ConversationNotice {
  if (typeof error === "object" && error !== null) {
    const value = error as { operation?: unknown; code?: unknown; message?: unknown };
    if (typeof value.message === "string") {
      return {
        code: typeof value.code === "string"
          ? value.code
          : typeof value.operation === "string" ? value.operation.toUpperCase().replaceAll("-", "_") : "CALL_ACTION_FAILED",
        message: value.message,
      };
    }
  }
  return { code: "CALL_ACTION_FAILED", message: "The call action could not be completed." };
}

function outcomeMayBeUnknown(error: unknown): boolean {
  if (typeof error !== "object" || error === null) return true;
  const status = (error as { status?: unknown }).status;
  return typeof status !== "number" || status === 0 || status >= 500;
}

function withCallStage(chrome: ChromeView, call: CallResponse): ChromeView {
  if (chrome.stage !== null) return chrome;
  const stage = call.state === "active" || call.state === "reconnecting"
    ? call.modality === "voice" ? "active_voice" : "active_text"
    : call.state === "complete" ? "ended"
    : call.state === "failed" ? "failed"
    : call.state === "connecting" ? "starting"
    : null;
  return {
    ...chrome,
    stage,
    modality: call.modality === "voice" ? "voice" : "text",
    failureCode: call.failureCode,
  };
}

export function usePairedConversation({
  role,
  call,
  authority,
  roomClient,
  kitClientFactory = defaultKitFactory,
}: {
  role: RoomRole;
  call: CallResponse;
  authority: ControllerAuthority;
  roomClient: RoomAccessClient;
  kitClientFactory?: KitClientFactory | undefined;
}): PairedConversation {
  const [events, setEvents] = useState<CompanionEnvelopeV1[]>([]);
  const [replyDraft, setReplyDraft] = useState<{ callId: string; text: string; nonce: string; suggestionId?: string | undefined }>();
  const [notice, setNotice] = useState<ConversationNotice | null>(null);
  const [replayReadyCallId, setReplayReadyCallId] = useState<string | null>(null);
  const authorityRef = useRef(authority);
  const cursorRef = useRef(0);
  const replayInFlight = useRef<Promise<void> | null>(null);
  const pendingMessageRef = useRef<PendingMessage | null>(null);
  const pendingAssistRef = useRef<PendingAssist | null>(null);
  const mounted = useRef(true);

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);

  useEffect(() => {
    authorityRef.current = authority;
  }, [authority]);

  const appendEvents = useCallback((incoming: CompanionEnvelopeV1[]) => {
    if (!mounted.current || incoming.length === 0) return;
    setEvents(current => {
      const byId = new Map(current.map(event => [event.eventId, event]));
      for (const event of incoming) byId.set(event.eventId, event);
      return [...byId.values()]
        .sort((left, right) => left.sequence - right.sequence)
        .slice(-MAX_HOST_EVENTS);
    });
  }, []);

  const kitClient = useMemo(() => role !== "agent" ? null : kitClientFactory({
    baseUrl: KIT_BASE,
    origin: () => window.location.origin,
    conversationId: call.callId,
    transport: "sse",
    withCredentials: true,
    requestContext: () => ({
      controllerId: authorityRef.current.controllerId,
      controllerEpoch: authorityRef.current.epoch,
    }),
    onEnvelope: event => appendEvents([event]),
    onError: error => {
      if (mounted.current) setNotice(safeNotice(error));
    },
  }), [appendEvents, call.callId, kitClientFactory, role]);

  const [assist, setAssist] = useState<CompanionClientState>(() => kitClient?.state ?? foldAssist([]));

  useEffect(() => {
    if (kitClient === null) {
      setAssist(foldAssist([]));
      return;
    }
    setAssist(kitClient.state);
    return kitClient.subscribe(setAssist);
  }, [kitClient]);

  const replay = useCallback((agentClient: HeadlessCompanionClient | null): Promise<void> => {
    if (replayInFlight.current !== null) return replayInFlight.current;
    const operation = (async () => {
      let complete = false;
      for (let pageNumber = 0; pageNumber < MAX_REPLAY_PAGES; pageNumber += 1) {
        const page = await roomClient.getEvents(
          call.callId,
          authorityRef.current,
          cursorRef.current,
          REPLAY_LIMIT,
        );
        const visible = role === "caller"
          ? page.events.filter(event => event.payload.type === "human_message")
          : page.events;
        appendEvents(visible);
        if (agentClient !== null) {
          for (const event of page.events) agentClient.ingestEnvelope(event);
        }
        cursorRef.current = page.nextSequence;
        if (page.replayComplete) {
          complete = true;
          break;
        }
      }
      if (!complete) {
        throw { code: "REPLAY_LIMIT_REACHED", message: "Conversation history is too large to recover in this browser." };
      }
      if (mounted.current) setNotice(null);
    })().catch(error => {
      if (mounted.current) setNotice(safeNotice(error));
      throw error;
    }).finally(() => {
      if (replayInFlight.current === operation) replayInFlight.current = null;
    });
    replayInFlight.current = operation;
    return operation;
  }, [appendEvents, call.callId, role, roomClient]);

  useEffect(() => {
    let active = true;
    setReplayReadyCallId(null);
    void (async () => {
      try {
        await replay(kitClient);
        if (!active) return;
        setReplayReadyCallId(call.callId);
        if (kitClient === null) return;
        await kitClient.connect();
      } catch {
        // Replay and transport errors are already projected into notice.
      }
    })();
    return () => {
      active = false;
      kitClient?.disconnect();
    };
  }, [call.callId, kitClient, replay]);

  useEffect(() => {
    if (role !== "caller") return;
    const timer = window.setInterval(() => void replay(null).catch(() => undefined), CALLER_POLL_MS);
    return () => window.clearInterval(timer);
  }, [replay, role]);

  const ingestMutationEvent = useCallback((event: CompanionEnvelopeV1) => {
    appendEvents([event]);
    cursorRef.current = Math.max(cursorRef.current, event.sequence);
    kitClient?.ingestEnvelope(event);
  }, [appendEvents, kitClient]);

  const sendPendingMessage = useCallback(async (pending: PendingMessage) => {
    const request: SendMessageRequest = {
      ...pending,
      lastSequence: Math.max(cursorRef.current, kitClient?.state.lastSequence ?? 0),
    };
    const commit = async (event: CompanionEnvelopeV1) => {
      ingestMutationEvent(event);
      pendingMessageRef.current = null;
      if (pending.usedSuggestionId) {
        await kitClient?.submitFeedback(pending.usedSuggestionId, "CLICKED_AND_COPIED");
      }
      if (mounted.current) setNotice(null);
    };
    try {
      await commit(await roomClient.sendMessage(call.callId, authorityRef.current, request));
    } catch (error) {
      let failure: unknown = error;
      // The controller lease can lapse under background-tab timer throttling
      // even though this tab is still the rightful holder. Reclaim once and
      // retry this exact request (same idempotency key) before surfacing the
      // conflict notice.
      if (isControlConflict(error)) {
        try {
          const controller = await roomClient.claimController(false);
          const authority: ControllerAuthority = { controllerId: roomClient.controllerId, epoch: controller.epoch };
          authorityRef.current = authority;
          await commit(await roomClient.sendMessage(call.callId, authority, request));
          return;
        } catch (retryError) {
          failure = retryError;
        }
      }
      if (!outcomeMayBeUnknown(failure)) pendingMessageRef.current = null;
      if (mounted.current) setNotice(safeNotice(failure));
    }
  }, [call.callId, ingestMutationEvent, kitClient, roomClient]);

  const queueMessage = useCallback((text: string, usedSuggestionId?: string) => {
    const existing = pendingMessageRef.current;
    if (existing !== null) {
      setNotice({ code: "MESSAGE_OUTCOME_UNKNOWN", message: "Retry the previous message before sending another." });
      return false;
    }
    const idempotencyKey = createActionId("message");
    const pending = {
      text,
      messageId: `message_${idempotencyKey.slice("message_".length)}`,
      idempotencyKey,
      usedSuggestionId,
    };
    pendingMessageRef.current = pending;
    void sendPendingMessage(pending);
    return true;
  }, [sendPendingMessage]);

  const onSendTurn = useCallback((authorRole: "end_user" | "human_agent", text: string) => {
    const expected = role === "caller" ? "end_user" : "human_agent";
    if (authorRole !== expected) {
      setNotice({ code: "ROLE_MISMATCH", message: "This browser cannot send for the other participant." });
      return false;
    }
    const suggestionId = authorRole === "human_agent" && replyDraft?.callId === call.callId ? replyDraft.suggestionId : undefined;
    const accepted = queueMessage(text, suggestionId);
    if (accepted && authorRole === "human_agent") setReplyDraft(undefined);
    return accepted;
  }, [queueMessage, role, replyDraft, call.callId]);

  const runAssist = useCallback(async (pending: PendingAssist) => {
    if (kitClient === null) return;
    try {
      if (pending.action === "inquiry") {
        await kitClient.ask(pending.text, {
          inquiryId: pending.idempotencyKey,
          idempotencyKey: pending.idempotencyKey,
        });
      } else {
        await kitClient.generateSummary(undefined, { idempotencyKey: pending.idempotencyKey });
      }
      pendingAssistRef.current = null;
      if (mounted.current) setNotice(null);
    } catch (error) {
      if (!outcomeMayBeUnknown(error)) pendingAssistRef.current = null;
      if (mounted.current) setNotice(safeNotice(error));
      throw error;
    }
  }, [kitClient]);

  const actions = useMemo<CockpitActions>(() => ({
    replyDraft: replyDraft?.callId === call.callId ? replyDraft : undefined,
    onSendTurn,
    onAsk: question => {
      const existing = pendingAssistRef.current;
      if (existing !== null) {
        setNotice({ code: "ASSIST_OUTCOME_UNKNOWN", message: "Retry the previous Agent Assist action first." });
        return;
      }
      const pending: PendingAssist = { action: "inquiry", text: question, idempotencyKey: createActionId("inquiry") };
      pendingAssistRef.current = pending;
      void runAssist(pending).catch(() => undefined);
    },
    onGenerateSummary: () => {
      const existing = pendingAssistRef.current;
      if (existing !== null) {
        setNotice({ code: "ASSIST_OUTCOME_UNKNOWN", message: "Retry the previous Agent Assist action first." });
        return Promise.reject(new Error("Retry the previous Agent Assist action first."));
      }
      const pending: PendingAssist = { action: "summary", idempotencyKey: createActionId("summary") };
      pendingAssistRef.current = pending;
      return runAssist(pending);
    },
    onUseReply: call.modality !== "chat" ? undefined : (suggestionId, text) => {
      setReplyDraft({ callId: call.callId, suggestionId, text, nonce: crypto.randomUUID() });
    },
    onFeedback: (suggestionId, rating, reasonCode) => {
      void kitClient?.submitFeedback(
        suggestionId,
        rating,
        reasonCode as SuggestionFeedbackReason | undefined,
      ).catch(error => {
        if (mounted.current) setNotice(safeNotice(error));
      });
    },
    // A freeform note rides the kit's editedText field; the control only
    // offers it from the thumbs-down path, so UNHELPFUL is honest.
    onComment: (suggestionId, editedText) => {
      void kitClient?.submitFeedback(suggestionId, "UNHELPFUL", undefined, editedText).catch(error => {
        if (mounted.current) setNotice(safeNotice(error));
      });
    },
    // REQ-C6: the gate card's Approve posts the kit's gate confirmation,
    // which the BFF turns into the provider's CONFIRM suggestion input.
    onDecideGate: (gateId, approved, overrides) => {
      return kitClient?.confirmGate(gateId, approved, overrides).catch(error => {
        if (mounted.current) setNotice(safeNotice(error));
        throw error;
      });
    },
    onStartWorkflow: kitClient === null ? undefined : (workflowId) => {
      return kitClient.startWorkflow(workflowId).catch(error => {
        if (mounted.current) setNotice(safeNotice(error));
        throw error;
      });
    },
    onCompleteStep: kitClient === null ? undefined : (workflowId, stepId, variables) => {
      return kitClient.completeStep(workflowId, stepId, variables).catch(error => {
        if (mounted.current) setNotice(safeNotice(error));
        throw error;
      });
    },
    onRevertStep: kitClient === null ? undefined : (workflowId, stepId) => {
      return kitClient.revertStep(workflowId, stepId).catch(error => {
        if (mounted.current) setNotice(safeNotice(error));
        throw error;
      });
    },
    onEditVariables: kitClient === null ? undefined : (workflowId, stepId, variables) => {
      return kitClient.editStepVariables(workflowId, stepId, variables).catch(error => {
        if (mounted.current) setNotice(safeNotice(error));
        throw error;
      });
    },
    onExitWorkflow: kitClient === null ? undefined : (workflowId) => {
      return kitClient.exitWorkflow(workflowId).catch(error => {
        if (mounted.current) setNotice(safeNotice(error));
        throw error;
      });
    },
  }), [kitClient, onSendTurn, call.callId, call.modality, replyDraft, runAssist]);

  const chrome = useMemo(() => withCallStage(foldChrome(events), call), [call, events]);
  const hasTranslations = Object.keys(assist.translations ?? {}).length > 0;
  const activeTranslationCallId = !["complete", "failed", "declined", "expired"].includes(call.state)
    ? call.callId
    : null;
  const {
    customerLanguage,
    translationActive,
    toggleTranslation,
  } = useTranslationSync({
    activeCallId: activeTranslationCallId,
    syncEnabled: role === "agent",
    hasTranslations,
  });

  return {
    kitClient,
    assist,
    chrome,
    actions,
    notice,
    replayReady: replayReadyCallId === call.callId,
    retryMessage: pendingMessageRef.current === null
      ? null
      : () => void sendPendingMessage(pendingMessageRef.current!),
    retryAssist: pendingAssistRef.current === null
      ? null
      : () => void runAssist(pendingAssistRef.current!).catch(() => undefined),
    clearNotice: () => setNotice(null),
    translationCapable: role === "agent",
    translationActive,
    customerLanguage,
    toggleTranslation,
  };
}
