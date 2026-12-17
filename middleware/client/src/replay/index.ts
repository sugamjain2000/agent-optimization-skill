/** Companion Replay: canonical recording state, without live-client capabilities. */
export { createInitialState, reduceCompanionEvent, reduceCompanionEvent as companionStateReducer } from '../core/canonical-reducer.js';
// The cockpit's proactive feed folds provider re-fires the same way in live
// and replay; exporting it here keeps the standalone Replay bundle inside its
// allow-listed kit surface (frontend/vite.replay.config.ts).
export { foldGuidanceFeed } from '../core/guidance-feed.js';
export * from '../core/recording.js';
export type {
  ExecutionState,
  StepState,
  WorkflowStepType,
  ToolExecutionState,
  ToolCallState,
  WorkflowExecutionStep,
  WorkflowStep,
  WorkflowStepView,
  WorkflowState,
  KnowledgeSourceItem,
  GuidanceItem,
  ReactiveMessagePartText,
  ReactiveMessagePartCitation,
  ReactiveMessagePart,
  ToolExecutionRecord,
  ToolCallSpec,
  ToolCallResultSpec,
  ToolCallInfoItem,
  ConfirmationGate,
  CompanionStatusPayload,
  SmartReplyPayload,
  SentimentPayload,
  SummarySectionPayload,
  ReactiveResponsePayload,
  ReactiveMessage,
  TranslationPayload,
  OperatorInquiryPayload,
  OperationUpdatePayload,
  OperationRecord,
  HostEventKind,
  CompanionEventKind,
  HostExtensionPayload,
  CompanionPayload,
  CompanionEnvelopeV1,
  CallStatus,
  AudioSpeakerState,
  CallSessionMetadata,
  CompanionClientState,
  SuggestionFeedbackRating,
  SuggestionFeedbackReason
} from '../core/types.js';
