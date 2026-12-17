/**
 * Ergonomic React Hooks for @gecx/companion-kit
 * 
 * Provides granular reactive hooks for the Proactive Upper Deck (SOP Stepper,
 * Guidance, Tool Gates), Reactive Lower Deck (Copilot Chat, Grounding Citations,
 * Scratchpad), Rich Surfaces (Sentiment, Summary, Smart Replies, Statuses),
 * Call Display Helpers, and Stream Connection Management.
 */

import { useState, useCallback, useMemo } from 'react';
import { useCompanionContext } from './CompanionContext.js';
import {
  GuidanceItem,
  WorkflowState,
  WorkflowOverrideAction,
  ReactiveMessage,
  ConfirmationGate,
  ToolExecutionRecord,
  CallSessionMetadata,
  AudioSpeakerState,
  SentimentPayload,
  CompanionStatusPayload,
  TranslationPayload,
  SuggestionFeedbackRating,
  SuggestionFeedbackReason,
} from '../core/types.js';

export interface UseCompanionReturn {
  // Connection & Stream state
  isStreaming: boolean;
  isGenerating: boolean;
  conversationId: string;
  lastTurnIndex: number;
  lastSequence: number;

  // Proactive Upper Deck State
  guidances: GuidanceItem[];
  workflow: WorkflowState | null;

  // Reactive Lower Deck State
  reactiveThread: ReactiveMessage[];
  blackboard: Record<string, unknown>;

  // Tools & Human-in-the-Loop Gates
  pendingGates: Record<string, ConfirmationGate>;
  executedTools: ToolExecutionRecord[];
  toolExecutions: ToolExecutionRecord[];

  // Rich Surfaces (G7, G11, G14)
  sentiment?: SentimentPayload | undefined;
  summary?: Record<string, string> | null | undefined;
  smartReplies?: Array<{ replyId: string; text: string }> | undefined;
  translations?: Record<string, TranslationPayload> | undefined;
  statuses?: CompanionStatusPayload[] | undefined;

  // Actions
  ask: (inquiryText: string) => Promise<void>;
  confirmGate: (gateId: string, approved: boolean, overrides?: Record<string, unknown>) => Promise<void>;
  respondToTool: (toolCallId: string, result: Record<string, unknown> | string) => Promise<void>;
  updateBlackboard: (variables: Record<string, unknown>) => void;
  generateSummary: (sections?: string[]) => Promise<void>;
  markSuggestionUsed: (suggestionId: string, text?: string) => Promise<void>;
  submitFeedback: (
    suggestionId: string,
    rating: SuggestionFeedbackRating,
    reasonCode?: SuggestionFeedbackReason,
    editedText?: string
  ) => Promise<void>;
  submitWorkflowAction: (action: WorkflowOverrideAction) => Promise<void>;
  startWorkflow: (workflowId: string) => Promise<void>;
  completeStep: (workflowId: string, stepId: string, variables?: Record<string, string>) => Promise<void>;
  revertStep: (workflowId: string, stepId: string) => Promise<void>;
  editStepVariables: (workflowId: string, stepId: string, variables: Record<string, string>) => Promise<void>;
  exitWorkflow: (workflowId: string) => Promise<void>;
  reset: () => void;
}

/**
 * Root hook accessing the full Companion Agent state and action dispatchers.
 */
export function useCompanion(): UseCompanionReturn {
  const { client, state } = useCompanionContext();

  return {
    isStreaming: state.isStreaming,
    isGenerating: state.isGenerating,
    conversationId: state.conversationId,
    lastTurnIndex: state.lastCommittedTurnIndex,
    lastSequence: state.lastSequence,
    guidances: state.guidances,
    workflow: state.workflow,
    reactiveThread: state.reactiveThread,
    blackboard: state.blackboard,
    pendingGates: state.pendingGates,
    executedTools: state.toolExecutions || state.executedTools,
    toolExecutions: state.toolExecutions || state.executedTools,
    sentiment: state.sentiment,
    summary: state.summary,
    smartReplies: state.smartReplies,
    translations: state.translations,
    statuses: state.statuses,
    ask: (text) => client.ask(text),
    confirmGate: (gateId, approved, overrides) => client.confirmGate(gateId, approved, overrides),
    respondToTool: (toolCallId, result) => client.respondToTool(toolCallId, result),
    updateBlackboard: (vars) => client.updateBlackboard(vars),
    generateSummary: (sections) => client.generateSummary(sections),
    markSuggestionUsed: (suggestionId, text) => client.markSuggestionUsed(suggestionId, text),
    submitFeedback: (id, rating, reason, text) => client.submitFeedback(id, rating, reason, text),
    submitWorkflowAction: (action) => client.submitWorkflowAction(action),
    startWorkflow: (workflowId) => client.startWorkflow(workflowId),
    completeStep: (workflowId, stepId, vars) => client.completeStep(workflowId, stepId, vars),
    revertStep: (workflowId, stepId) => client.revertStep(workflowId, stepId),
    editStepVariables: (workflowId, stepId, vars) => client.editStepVariables(workflowId, stepId, vars),
    exitWorkflow: (workflowId) => client.exitWorkflow(workflowId),
    reset: () => client.reset(),
  };
}

/**
 * Focus specifically on the Proactive Guidance and SOP checklist stream.
 */
export function useCompanionGuidance(): {
  guidances: GuidanceItem[];
  suggestedReplies: Array<{ text: string; confidence?: number | undefined }>;
  activeChecklist: Array<{ guideline: string; state: string }>;
} {
  const { state } = useCompanionContext();

  const suggestedReplies = useMemo(() => {
    return state.guidances
      .filter((g) => g.suggestedReply != null)
      .map((g) => ({ text: g.suggestedReply!.text, confidence: g.suggestedReply!.confidence ?? undefined }));
  }, [state.guidances]);

  const activeChecklist = useMemo(() => {
    return state.guidances
      .filter((g) => g.suggestedAction != null)
      .map((g) => ({
        guideline: g.suggestedAction!.guideline,
        state: g.suggestedAction!.state,
      }));
  }, [state.guidances]);

  return {
    guidances: state.guidances,
    suggestedReplies,
    activeChecklist,
  };
}

/**
 * Focus specifically on the dynamic SOP workflow state machine.
 */
export function useCompanionWorkflow(): {
  workflow: WorkflowState | null;
  activeStep: WorkflowState['steps'][number] | null;
  steps: WorkflowState['steps'];
  isComplete: boolean;
  activeStepIndex: number;
  totalSteps: number;
  startWorkflow: (workflowId: string) => Promise<void>;
  completeStep: (workflowId: string, stepId: string, variables?: Record<string, string>) => Promise<void>;
  revertStep: (workflowId: string, stepId: string) => Promise<void>;
  editStepVariables: (workflowId: string, stepId: string, variables: Record<string, string>) => Promise<void>;
  exitWorkflow: (workflowId: string) => Promise<void>;
} {
  const { client, state } = useCompanionContext();
  const workflow = state.workflow;

  const steps = useMemo(() => workflow?.steps || [], [workflow]);
  const activeStepIndex = useMemo(() => {
    if (!workflow) return -1;
    return steps.findIndex((s) => s.stepId === workflow.activeStepId);
  }, [workflow, steps]);

  const activeStep = activeStepIndex >= 0 ? steps[activeStepIndex] ?? null : null;
  const isComplete = workflow?.executionState === 'COMPLETED';

  return {
    workflow,
    activeStep,
    steps,
    isComplete,
    activeStepIndex,
    totalSteps: steps.length,
    startWorkflow: (workflowId) => client.startWorkflow(workflowId),
    completeStep: (workflowId, stepId, vars) => client.completeStep(workflowId, stepId, vars),
    revertStep: (workflowId, stepId) => client.revertStep(workflowId, stepId),
    editStepVariables: (workflowId, stepId, vars) => client.editStepVariables(workflowId, stepId, vars),
    exitWorkflow: (workflowId) => client.exitWorkflow(workflowId),
  };
}

/**
 * Focus on pending Human-in-the-Loop confirmation gates for server-side tools.
 */
export function useCompanionGate(): {
  pendingGates: ConfirmationGate[];
  hasPendingGates: boolean;
  confirmGate: (gateId: string, approved: boolean, overrides?: Record<string, unknown>) => Promise<void>;
  approve: (gateId: string, overrides?: Record<string, unknown>) => Promise<void>;
  reject: (gateId: string) => Promise<void>;
} {
  const { client, state } = useCompanionContext();
  const pendingGates = useMemo(
    () => Object.values(state.pendingGates || {}),
    [state.pendingGates]
  );

  const confirmGate = useCallback(
    (gateId: string, approved: boolean, overrides?: Record<string, unknown>) =>
      client.confirmGate(gateId, approved, overrides),
    [client]
  );

  const approve = useCallback(
    (gateId: string, overrides?: Record<string, unknown>) =>
      client.confirmGate(gateId, true, overrides),
    [client]
  );

  const reject = useCallback(
    (gateId: string) => client.confirmGate(gateId, false),
    [client]
  );

  return {
    pendingGates,
    hasPendingGates: pendingGates.length > 0,
    confirmGate,
    approve,
    reject,
  };
}

/**
 * Focus on server-side and client-side tool execution tracking.
 */
export function useCompanionTools(): {
  executedTools: ToolExecutionRecord[];
  toolExecutions: ToolExecutionRecord[];
  pendingGates: ConfirmationGate[];
  latestToolResult: ToolExecutionRecord | null;
  respondToTool: (toolCallId: string, result: Record<string, unknown> | string) => Promise<void>;
} {
  const { client, state } = useCompanionContext();

  const toolList = state.toolExecutions || state.executedTools || [];
  const pendingGates = useMemo(
    () => Object.values(state.pendingGates || {}),
    [state.pendingGates]
  );

  const latestToolResult = useMemo(() => {
    if (toolList.length === 0) return null;
    return toolList[toolList.length - 1] ?? null;
  }, [toolList]);

  return {
    executedTools: toolList,
    toolExecutions: toolList,
    pendingGates,
    latestToolResult,
    respondToTool: (toolCallId, result) => client.respondToTool(toolCallId, result),
  };
}

/**
 * Focus on shared call scratchpad notes and blackboard variables.
 */
export function useCompanionScratchpad(): {
  blackboard: Record<string, unknown>;
  updateBlackboard: (variables: Record<string, unknown>) => void;
  getVariable: <T = unknown>(key: string) => T | undefined;
} {
  const { client, state } = useCompanionContext();

  const getVariable = useCallback(
    <T = unknown>(key: string): T | undefined => {
      return state.blackboard[key] as T | undefined;
    },
    [state.blackboard]
  );

  return {
    blackboard: state.blackboard,
    updateBlackboard: (vars) => client.updateBlackboard(vars),
    getVariable,
  };
}

/**
 * Focus on grounding search citations emitted by Vertex AI Search or Knowledge Agent.
 */
export function useCompanionCitations(): {
  citations: Array<{ title: string; uri: string; snippet?: string | undefined }>;
  selectedCitation: { title: string; uri: string; snippet?: string | undefined } | null;
  selectCitation: (citation: { title: string; uri: string; snippet?: string | undefined } | null) => void;
} {
  const { state } = useCompanionContext();
  const [selectedCitation, setSelectedCitation] = useState<{
    title: string;
    uri: string;
    snippet?: string | undefined;
  } | null>(null);

  const citations = useMemo(() => {
    const list: Array<{ title: string; uri: string; snippet?: string | undefined }> = [];

    // Extract from guidance knowledge sources
    for (const guidance of state.guidances) {
      if (guidance.knowledgeSources) {
        for (const ks of guidance.knowledgeSources) {
          list.push({
            title: ks.title,
            uri: ks.uri || '',
            snippet: ks.snippets?.[0],
          });
        }
      }
    }

    // Extract from reactive messages grounding
    for (const msg of state.reactiveThread) {
      if (msg.grounding) {
        for (const g of msg.grounding) {
          list.push({
            title: g.title,
            uri: g.uri || '',
          });
        }
      }
    }

    return list;
  }, [state.guidances, state.reactiveThread]);

  return {
    citations,
    selectedCitation,
    selectCitation: setSelectedCitation,
  };
}

/**
 * Focus on connection status and stream telemetry.
 */
export function useCompanionConnection(): {
  isStreaming: boolean;
  isGenerating: boolean;
  conversationId: string;
  lastTurnIndex: number;
  lastSequence: number;
} {
  const { state } = useCompanionContext();

  return {
    isStreaming: state.isStreaming,
    isGenerating: state.isGenerating,
    conversationId: state.conversationId,
    lastTurnIndex: state.lastCommittedTurnIndex,
    lastSequence: state.lastSequence,
  };
}

/**
 * Focus on live sentiment analysis and advocate emotional cues (G7 & G11).
 */
export function useCompanionSentiment(): {
  sentiment: SentimentPayload | undefined;
  score: number;
  mood: 'POSITIVE' | 'NEUTRAL' | 'NEGATIVE';
} {
  const { state } = useCompanionContext();
  const sentiment = state.sentiment;

  return {
    sentiment,
    score: sentiment?.score ?? 0,
    mood: sentiment?.sentiment ?? 'NEUTRAL',
  };
}

/**
 * Focus on conversation summarization and manual summary triggering (G7 & G11).
 */
export function useCompanionSummary(): {
  summary: Record<string, string> | null;
  isGenerating: boolean;
  generateSummary: (sections?: string[]) => Promise<void>;
} {
  const { client, state } = useCompanionContext();

  const generateSummary = useCallback(
    (sections?: string[]) => client.generateSummary(sections),
    [client]
  );

  return {
    summary: state.summary ?? null,
    isGenerating: state.isGenerating,
    generateSummary,
  };
}

/**
 * Focus on proactive smart replies and reply adoption feedback (G7 & G11).
 */
export function useCompanionSmartReplies(): {
  replies: Array<{ replyId: string; text: string }>;
  markUsed: (replyId: string, text?: string) => Promise<void>;
} {
  const { client, state } = useCompanionContext();

  const markUsed = useCallback(
    (replyId: string, text?: string) => client.markSuggestionUsed(replyId, text),
    [client]
  );

  return {
    replies: state.smartReplies || [],
    markUsed,
  };
}

/**
 * Focus on companion runtime status notifications, degradations, and errors (G7 & G11).
 */
export function useCompanionStatuses(): {
  statuses: CompanionStatusPayload[];
  latestStatus: CompanionStatusPayload | null;
  hasDegradation: boolean;
} {
  const { state } = useCompanionContext();
  const statuses = state.statuses || [];
  const latestStatus = statuses[statuses.length - 1] ?? null;
  const hasDegradation = statuses.some(
    (s) => s.state === 'unavailable' || s.state === 'failed' || s.state === 'truncated'
  );

  return {
    statuses,
    latestStatus,
    hasDegradation,
  };
}

/**
 * Focus on live turn translation and multi-lingual conversation support (G14).
 * Translations are indexed by `messageId` (or turn identifier) for O(1) transcript joins.
 * Consumers should join on `messageId`; sequential fallback keys are defensive for unkeyed frames.
 */
export function useCompanionTranslation(messageId?: string): {
  translation: TranslationPayload | undefined;
  translations: Record<string, TranslationPayload>;
  hasTranslation: boolean;
} {
  const { state } = useCompanionContext();
  const translations = state.translations || {};
  const translation = messageId ? translations[messageId] : undefined;

  return {
    translation,
    translations,
    hasTranslation: translation !== undefined,
  };
}

/**
 * Focus on suggestion feedback and quality ratings.
 */
export function useCompanionFeedback(): {
  submitFeedback: (
    suggestionId: string,
    rating: SuggestionFeedbackRating,
    reasonCode?: SuggestionFeedbackReason,
    editedText?: string
  ) => Promise<void>;
  rate: (
    suggestionId: string,
    rating: SuggestionFeedbackRating,
    reasonCode?: SuggestionFeedbackReason
  ) => Promise<void>;
} {
  const { client } = useCompanionContext();

  const submitFeedback = useCallback(
    (
      suggestionId: string,
      rating: SuggestionFeedbackRating,
      reasonCode?: SuggestionFeedbackReason,
      editedText?: string
    ) => client.submitFeedback(suggestionId, rating, reasonCode, editedText),
    [client]
  );

  const rate = useCallback(
    (
      suggestionId: string,
      rating: SuggestionFeedbackRating,
      reasonCode?: SuggestionFeedbackReason
    ) => client.submitFeedback(suggestionId, rating, reasonCode),
    [client]
  );

  return {
    submitFeedback,
    rate,
  };
}

/**
 * Focus on the live voice session derived display state and speaker activity (G12).
 * Strictly display-only derived state. Call controls (Mute, Hold, End) belong to
 * the host application's telephony transport, not the headless kit.
 */
export function useCompanionCallSession(): {
  callSession: CallSessionMetadata | null;
  isInCall: boolean;
  activeSpeaker: AudioSpeakerState;
  isMuted: boolean;
  isOnHold: boolean;
  durationFormatted: string;
} {
  const { state } = useCompanionContext();

  const callSession = useMemo(() => {
    if (state.callSession) return state.callSession;
    if (!state.isStreaming) return null;

    // Derived display metadata from active streaming state
    return {
      callId: `call-${state.conversationId}`,
      callerId: 'Active Voice Call',
      channel: 'Voice / Telephony',
      durationSeconds: 0,
      status: 'IN_CALL' as const,
      activeSpeaker: (state.isGenerating ? 'CALLER' : 'SILENCE') as AudioSpeakerState,
      isMuted: false,
      isOnHold: false,
    };
  }, [state.callSession, state.conversationId, state.isStreaming, state.isGenerating]);

  const durationFormatted = useMemo(() => {
    if (!callSession) return '00:00';
    const totalSec = callSession.durationSeconds;
    const mins = Math.floor(totalSec / 60);
    const secs = totalSec % 60;
    return `${mins.toString().padStart(2, '0')}:${secs.toString().padStart(2, '0')}`;
  }, [callSession]);

  return {
    callSession,
    isInCall: callSession ? (callSession.status === 'IN_CALL' || callSession.status === 'ON_HOLD') : false,
    activeSpeaker: callSession?.activeSpeaker || 'SILENCE',
    isMuted: callSession?.isMuted ?? false,
    isOnHold: callSession?.isOnHold ?? false,
    durationFormatted,
  };
}

export interface UseCompanionAudioActivityOptions {
  audioStream?: MediaStream | null;
}

/**
 * Headless audio activity and visualizer seam (G12).
 * Exposes active speaker telemetry and speaking states for audio visualizers (e.g. GECX orb).
 */
export function useCompanionAudioActivity(_options?: UseCompanionAudioActivityOptions): {
  activeSpeaker: AudioSpeakerState;
  isSpeaking: boolean;
  audioLevel: number;
  callerSpeaking: boolean;
  advocateSpeaking: boolean;
} {
  const { state } = useCompanionContext();

  const activeSpeaker: AudioSpeakerState = useMemo(() => {
    if (state.callSession?.activeSpeaker) {
      return state.callSession.activeSpeaker;
    }
    if (state.isGenerating) {
      return 'CALLER';
    }
    return 'SILENCE';
  }, [state.callSession, state.isGenerating]);

  const callerSpeaking = activeSpeaker === 'CALLER' || activeSpeaker === 'BOTH';
  const advocateSpeaking = activeSpeaker === 'ADVOCATE' || activeSpeaker === 'BOTH';
  const isSpeaking = activeSpeaker !== 'SILENCE';
  const audioLevel = isSpeaking ? (state.isGenerating ? 0.75 : 0.4) : 0;

  return {
    activeSpeaker,
    isSpeaking,
    audioLevel,
    callerSpeaking,
    advocateSpeaking,
  };
}
