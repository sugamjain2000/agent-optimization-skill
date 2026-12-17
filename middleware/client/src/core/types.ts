/**
 * Core type definitions for @gecx/companion-kit
 * 
 * Defines the canonical wire contract, normalized event payloads,
 * DLP-compliant tool execution records, and reactive state stores for
 * Google Customer Engagement Suite (CES), Dialogflow v2beta1, and Agent Assist.
 */

export type ExecutionState =
  | 'EXECUTION_STATE_UNSPECIFIED'
  | 'RUNNING'
  | 'COMPLETED'
  | 'FAILED'
  | 'PAUSED'
  | 'MANUALLY_EXITED';

export type StepState =
  | 'NOT_STARTED'
  | 'ACTIVE'
  | 'DONE'
  | 'FAILED'
  | 'SKIPPED';

export type ToolExecutionState =
  | 'TRIGGERED'
  | 'RUNNING'
  | 'NEEDS_CONFIRMATION'
  | 'COMPLETED'
  | 'FAILED'
  | 'CANCELLED';

// Backward compatibility alias
export type ToolCallState = ToolExecutionState;

export type CompanionStepType = 'SYSTEM_ACTION' | 'INFORMATION_COLLECTION' | 'MANUAL_ACTION' | 'INFORMATIONAL_MESSAGE' | 'END_WORKFLOW';

export type WorkflowStepType =
  | 'SYSTEM_ACTION'
  | 'INFORMATION_COLLECTION'
  | 'MANUAL_ACTION'
  | 'INFORMATIONAL_MESSAGE'
  | 'END_WORKFLOW'
  | 'STEP_TYPE_UNSPECIFIED';

export interface CompanionSuggestedWorkflow {
  workflowId: string;
  displayName?: string | undefined;
  description?: string | null | undefined;
  workflowTitle?: string | undefined;
  workflowDescription?: string | undefined;
}

export type SuggestedWorkflowItem = CompanionSuggestedWorkflow;

export interface CompanionWorkflowVariable {
  name: string;
  value: string | boolean;
  type?: 'string' | 'boolean' | 'enum' | undefined;
  enumValues?: string[] | undefined;
}

export interface CompanionStepBranch {
  condition: string;
  nextStepId: string;
}

export interface WorkflowExecutionStep {
  stepId: string;
  stepTitle: string;
  toolExecutionId?: string | null;
  step_type?: WorkflowStepType;
  suggested_reply?: string | null;
  tool_execution_id?: string | null;
  stepType?: WorkflowStepType | undefined;
  description?: string | null | undefined;
  stepDescription?: string | undefined;
  instruction?: string | undefined;
  state: StepState;
  outcome?: string | null | undefined;
  requiredVariables?: string[] | undefined;
  collectedVariables?: Record<string, unknown> | undefined;
  stepVariables?: Record<string, unknown> | undefined;
  variables?: CompanionWorkflowVariable[] | undefined;
  suggestedReply?: string | null | undefined;
  verbatim?: boolean | undefined;
  messageSuggestionConfig?: {
    content?: string | undefined;
    guidance?: string | undefined;
    verbatim?: boolean | undefined;
  } | undefined;
  outputVariableMappings?: Record<string, string> | undefined;
  branchingComplete?: boolean | undefined;
  branches?: CompanionStepBranch[] | undefined;
  inputs?: Record<string, unknown> | undefined;
  outputs?: Record<string, unknown> | undefined;
  toolAction?: {
    toolReference?: string | undefined;
    confirmationRequirement?: 'REQUIRED' | 'NOT_REQUIRED' | undefined;
  } | undefined;
  humanAgentAction?: {
    instruction?: string | undefined;
  } | undefined;
  action?: {
    type: CompanionStepType | 'INFO_COLLECTION';
    toolReference?: string | undefined;
    needsConfirmation?: boolean | undefined;
    confirmationRequirement?: 'REQUIRED' | 'NOT_REQUIRED' | undefined;
  } | undefined;
}

export type CompanionWorkflowStep = WorkflowExecutionStep;
export type WorkflowStep = WorkflowExecutionStep;
export type WorkflowStepView = WorkflowExecutionStep;

export interface WorkflowState {
  workflowId: string;
  workflowDisplayName: string;
  workflowTitle?: string | undefined;
  workflowDescription?: string | undefined;
  executionId?: number | undefined;
  executionState: ExecutionState;
  activeStepId: string;
  steps: WorkflowExecutionStep[];
  variables?: CompanionWorkflowVariable[] | undefined;
  suggestedWorkflows?: CompanionSuggestedWorkflow[] | undefined;
}

export type CompanionWorkflowState = WorkflowState;

export interface WorkflowOverrideAction {
  action: 'start_workflow' | 'complete_step' | 'revert_step' | 'edit_variables' | 'exit_workflow';
  workflowId: string;
  stepId?: string | undefined;
  variables?: Record<string, string> | undefined;
}

/** Canonical grounding kind. The gateway labels every reactive citation
 * `web` or `document` (`provider_events/normalizer.py` `_citations`), and
 * this is the only vocabulary that reaches state, recordings and the UIM
 * adapter. */
export type CitationSourceKind = 'web' | 'document';

/** What a Companion backend may put on the wire. A non-console backend
 * labels a retrieved document `retrieved_context` (the provider's own
 * grounding-chunk field name); the reducer normalizes that alias to
 * `document` so one vocabulary reaches state. Recordings stay strict —
 * `recording-schema.ts` is generated from the gateway DTOs and admits only
 * the canonical pair. */
export type WireCitationSourceKind = CitationSourceKind | 'retrieved_context';

export interface KnowledgeSourceItem {
  title: string;
  uri?: string | null;
  snippets?: string[];
  /** Distinguishes a retrieved document/article from a web result, so the
   * UIM adapter can emit `retrievedContext` vs `web` grounding chunks.
   * The gateway does not label proactive knowledge sources at all — they come
   * from the provider's guidance articles and carry snippets — so an absent
   * value reads as a retrieved document on that path. */
  sourceKind?: CitationSourceKind | null;
}

export interface GuidanceItem {
  id: string;
  contentId?: string | null | undefined; // Semantic content hash for deduplication
  title: string;
  suggestedReply?: {
    text: string;
    /** Present only where a scorer provides one — live guidance carries
     * a bare reply string (wire truth 2026-08-27). */
    confidence?: number | null;
  } | null | undefined;
  suggestedAction?: {
    guideline: string;
    goalId?: string | null;
    isChecklist?: boolean | null;
    state: StepState;
  } | null | undefined;
  instructionSource?: {
    condition?: string | null;
    actions?: string[];
    playbookName?: string | null;
    ruleId?: string | null;
    stepIndex?: number | null;
  } | null | undefined;
  knowledgeSources?: KnowledgeSourceItem[] | undefined;
  suggestedQuestions?: Array<{
    query: string;
    answer: string;
  }> | undefined;
  suggestedQueriesAndAnswers?: Array<{
    query: string;
    answer: string;
  }> | undefined;
  workflowState?: WorkflowState | null | undefined;
  suggestedWorkflows?: CompanionSuggestedWorkflow[] | undefined;
  toolExecutions?: ToolExecutionRecord[] | undefined;
}

export interface ReactiveMessagePartText {
  type: 'text';
  text: string;
}

export interface ReactiveMessagePartCitation {
  type: 'citation';
  title: string;
  uri?: string | null;
  snippet?: string | null;
  /** Distinguishes a retrieved document/article from a web result, so the
   * UIM adapter can emit `retrievedContext` vs `web` grounding chunks.
   * Wire-tolerant: `retrieved_context` is accepted here and normalized to
   * `document` by the reducer. */
  sourceKind?: WireCitationSourceKind | null;
}

export type ReactiveMessagePart = ReactiveMessagePartText | ReactiveMessagePartCitation;

export interface ToolExecutionRecord {
  executionId: string;
  displayName: string;
  tool?: string | undefined;
  action?: string | undefined;
  state: ToolExecutionState;
  resultPreview?: string | null | undefined; // Text-only, bounded (<= 2000 chars), DLP-safe
  truncated?: boolean | undefined;
  error?: string | null | undefined;
  retryable?: boolean | null | undefined;
  confirmationPrompt?: string | null | undefined;
  executedAt?: string | null | undefined;
  /**
   * D4: DLP-safe, server-projected key→string summary of this call's
   * inputs (G2-R1) — never raw `inputParameters`. A `ConfirmationGate`
   * already carries this for a pending call; the module's tool card and
   * tool-history detail read call inputs too, so the same bounded
   * summary belongs here.
   */
  parameterSummary?: Record<string, string> | undefined;
  /**
   * D4: the tool's own static, authoring-time description (its
   * instructions to the model — text only, never per-call arguments),
   * e.g. "Look up a member's whole bounded record…". Distinct from
   * `tool`/`action`, which stay short opaque names. Feeds the module's
   * `toolCall.toolDisplayDetails`.
   */
  toolDescription?: string | null | undefined;
  /**
   * DLP-safe, server-projected key→string subset of this call's parameters
   * that the operator may edit before confirming a gate (REQ-D3 second
   * clause). Only these keys are ever forwarded back from a module Run
   * click's edited parameters — never the masked `parameterSummary`.
   */
  reviewParameters?: Record<string, string> | null | undefined;
  /**
   * Server-projected, bounded completion receipt for a finished execution —
   * distinct from `resultPreview`: the newer wire field the gateway emits
   * (`resultReceipt`), preferred over `resultPreview` when both are present.
   */
  resultReceipt?: string | null | undefined;
}

// Backward compatibility aliases
export interface ToolCallSpec {
  id?: string;
  executionId?: string;
  displayName?: string;
  tool: string;
  action: string;
  state?: ToolExecutionState;
  confirmationPrompt?: string;
  parameterSummary?: Record<string, string>;
  toolDescription?: string;
  reviewParameters?: Record<string, string> | null;
  resultPreview?: string;
  resultReceipt?: string | null;
  truncated?: boolean;
  error?: string;
  retryable?: boolean;
  executedAt?: string;
}

export interface ToolCallResultSpec {
  tool: string;
  action: string;
  rawContent?: string;
  content?: Record<string, unknown> | string;
  /** Server-projected, bounded completion receipt — preferred over a
   * derived `resultPreview` when the wire supplies it directly. */
  resultReceipt?: string | null;
  error?: {
    message: string;
    code?: number | string;
    retryable?: boolean;
  } | string;
}

export interface ToolCallInfoItem {
  toolCall: ToolCallSpec;
  toolCallResult?: ToolCallResultSpec | undefined;
  parameterSummary?: Record<string, string> | undefined;
}

export interface ConfirmationGate {
  id: string;
  gateId: string;
  executionId: string;
  actionDescription: string;
  parameterSummary?: Record<string, string>; // Bounded key-value summary, never raw credentials/PII
  riskLevel?: 'LOW' | 'MEDIUM' | 'HIGH' | null;
  status: 'PENDING' | 'CONFIRMED' | 'REJECTED';
  timestamp: string;
}

export interface CompanionStatusPayload {
  stage: 'proactive' | 'reactive' | 'summary' | 'tool' | 'correlation';
  state: 'unavailable' | 'failed' | 'unsupported' | 'truncated';
  code: string;
  message?: string | null;
}

export interface SmartReplyPayload {
  replies: Array<{
    replyId: string;
    text: string;
    confidence?: number | null;
  }>;
}

export interface SentimentPayload {
  messageId?: string | null;
  score: number; // Range -1.0 to 1.0
  magnitude?: number | null;
  sentiment: 'POSITIVE' | 'NEUTRAL' | 'NEGATIVE';
}

export interface SummarySectionPayload {
  summaryId: string;
  sections: Record<string, string>;
  generator?: string | null;
}

export interface ReactiveResponsePayload {
  inquiryId: string;
  response: string;
  groundingSources?: Array<{
    title: string;
    uri: string;
    snippet?: string | null | undefined;
    sourceKind?: CitationSourceKind | null | undefined;
  }> | undefined;
  toolExecutions?: ToolExecutionRecord[] | undefined;
}

export interface ReactiveMessage {
  id: string;
  role: 'user' | 'assistant' | 'system';
  content: string;
  timestamp: string;
  operationId?: string | undefined;
  grounding?: Array<{
    title: string;
    uri: string;
    snippet?: string | null | undefined;
    sourceKind?: CitationSourceKind | null | undefined;
  }> | undefined;
  toolExecutions?: ToolExecutionRecord[] | undefined;
  // Deprecated alias
  toolCalls?: ToolCallSpec[] | undefined;
}

export interface TranslationPayload {
  messageId?: string | null;
  originalText?: string | null;
  translatedText: string;
  sourceLanguage?: string | null;
  targetLanguage: string;
  authorRole?: 'end_user' | 'human_agent' | 'automated_agent' | null;
}

export interface OperatorInquiryPayload {
  inquiryId: string;
  question: string;
  operationId?: string | null;
  occurredAt?: string | null;
}

export interface OperationUpdatePayload {
  operationId: string;
  state: 'submitted' | 'waiting' | 'completed' | 'failed';
  question?: string | null;
  errorMessage?: string | null;
}

/** A reactive operation as client state (G15-R1): every operation seen
 * on the stream, keyed by operationId. `isGenerating` is derived from
 * this map whenever it is non-empty, so overlapping operations cannot
 * cancel each other's running state. */
export interface OperationRecord {
  operationId: string;
  state: 'submitted' | 'waiting' | 'completed' | 'failed';
  question?: string | undefined;
  errorMessage?: string | undefined;
  /** occurredAt of the first event that referenced this operation. */
  startedAt: string;
  /** occurredAt of the latest event that touched it. */
  updatedAt: string;
}

export type HostEventKind = `host.${string}` | `custom.${string}`;

export type CompanionEventKind =
  | 'conversation.state'
  | 'participant.media'
  | 'message.upsert'
  | 'companion.surface.upsert'
  // `translation` predates the dotted convention and stays as-is:
  // renaming buys no function and every emitter already uses it
  // (G14 nit (a), closed as accepted).
  | 'translation'
  | 'operation.update'
  | 'operator.inquiry'
  | 'workflow.update'
  | 'gate.pending'
  | 'tool.execution'
  | HostEventKind
  | (string & {});

export type HostExtensionPayload = {
  type: `host_${string}` | `custom_${string}`;
  [key: string]: unknown;
};

export type CompanionPayload =
  | { type: 'conversation_state'; stage: 'starting' | 'active_text' | 'active_voice' | 'ending' | 'ended' | 'failed'; modality?: 'text' | 'voice' | null; failureCode?: string | null }
  | { type: 'participant_media'; speaker: 'CALLER' | 'ADVOCATE'; state: 'connecting' | 'live' | 'muted' | 'closed'; muted: boolean }
  | { type: 'human_message'; messageId: string; authorRole: 'end_user' | 'human_agent' | 'virtual_agent'; text: string }
  | { type: 'companion_message'; messageId: string; role: 'companion'; parts: ReactiveMessagePart[]; toolExecutions?: ToolExecutionRecord[]; operationId?: string | null }
  | { type: 'operator_inquiry'; inquiryId: string; question: string; operationId?: string | null; occurredAt?: string | null }
  | { type: 'operation_update'; operationId: string; state: 'submitted' | 'waiting' | 'completed' | 'failed'; question?: string | null; errorMessage?: string | null }
  | ({ type: 'proactive_guidance'; guidanceId: string } & Pick<GuidanceItem, 'contentId' | 'title' | 'suggestedReply' | 'suggestedAction' | 'instructionSource' | 'knowledgeSources' | 'suggestedQuestions' | 'workflowState' | 'suggestedWorkflows' | 'toolExecutions'>)
  | ({ type: 'companion_status' } & CompanionStatusPayload)
  | ({ type: 'smart_reply' } & SmartReplyPayload)
  | ({ type: 'sentiment' } & SentimentPayload)
  | ({ type: 'summary' } & SummarySectionPayload)
  | ({ type: 'translation' } & TranslationPayload)
  | { type: 'workflow_state'; workflow: WorkflowState }
  | { type: 'gate_pending'; gate: ConfirmationGate }
  | { type: 'tool_execution'; execution: ToolExecutionRecord }
  | { type: 'blackboard_update'; variables: Record<string, unknown> }
  | { type: 'host_delivery_failure'; messageId: string; failureStatus: number; failureCode: string }
  | HostExtensionPayload;

/**
 * Canonical envelope with strictly monotonic sequence and eventId deduplication
 */
export interface CompanionEnvelopeV1 {
  schemaVersion: 'companion_event_v1';
  eventId: string;
  conversationId: string;
  sequence: number;
  occurredAt: string;
  kind: CompanionEventKind;
  payload: CompanionPayload;
}

/**
 * Legacy Dialogflow Field 10 envelope adapter format
 */
export interface CompanionSuggestionPayload {
  guidances?: GuidanceItem[];
  reactiveResponse?: ReactiveResponsePayload;
  toolCallInfo?: ToolCallInfoItem[];
  workflowState?: WorkflowState;
  sentiment?: SentimentPayload;
  smartReplies?: SmartReplyPayload;
  summary?: SummarySectionPayload;
  translation?: TranslationPayload;
}

export interface LegacyCompanionEnvelope {
  conversation: string;
  turnIndex: number;
  timestamp: string;
  generateCompanionSuggestionsResponse: CompanionSuggestionPayload;
  eventId?: string;
  sequence?: number;
}

export type CompanionEnvelope = CompanionEnvelopeV1 | LegacyCompanionEnvelope;

export type CallStatus =
  | 'IDLE'
  | 'RINGING'
  | 'IN_CALL'
  | 'ON_HOLD'
  | 'WRAPPING_UP'
  | 'DISCONNECTED';

export type AudioSpeakerState =
  | 'CALLER'
  | 'ADVOCATE'
  | 'BOTH'
  | 'SILENCE';

export interface CallSessionMetadata {
  callId: string;
  callerId: string;
  callerName?: string;
  channel: string;
  durationSeconds: number;
  status: CallStatus;
  activeSpeaker: AudioSpeakerState;
  isMuted: boolean;
  isOnHold: boolean;
  audioCodec?: string;
}

export interface CompanionClientState {
  conversationId: string;
  lastSequence: number;
  lastCommittedTurnIndex: number;
  seenEventIds: Record<string, boolean>; // JSON-serializable dedup map
  isStreaming: boolean;
  isGenerating: boolean;
  guidances: GuidanceItem[];
  workflow: WorkflowState | null;
  reactiveThread: ReactiveMessage[];
  /** Reactive operations by operationId (G15-R1); drives isGenerating
   * whenever non-empty. */
  operations: Record<string, OperationRecord>;
  pendingGates: Record<string, ConfirmationGate>; // JSON-serializable plain object
  executedTools: ToolExecutionRecord[];
  toolExecutions: ToolExecutionRecord[];
  blackboard: Record<string, unknown>;
  smartReplies?: SmartReplyPayload['replies'];
  sentiment?: SentimentPayload;
  summary?: Record<string, string> | null;
  translations?: Record<string, TranslationPayload>;
  statuses?: CompanionStatusPayload[];
  callSession?: CallSessionMetadata | null;
}

/** Non-secret host authority read immediately before each network action. */
export interface ClientRequestContext {
  controllerId?: string;
  controllerEpoch?: number;
}

/** Small structural surface used by the zero-dependency core and test hosts. */
export interface ClientEventSource {
  onopen: ((event: Event) => void) | null;
  onmessage: ((event: MessageEvent<string>) => void) | null;
  onerror: ((event: Event) => void) | null;
  close(): void;
}

export type ClientEventSourceFactory = (
  url: string,
  options: EventSourceInit,
) => ClientEventSource;

export interface ClientWebSocket {
  onopen: ((event: Event) => void) | null;
  onmessage: ((event: MessageEvent<string>) => void) | null;
  onerror: ((event: Event) => void) | null;
  onclose: ((event: CloseEvent) => void) | null;
  close(): void;
}

export type ClientWebSocketFactory = (url: string) => ClientWebSocket;

export type ClientFetch = (
  input: string | URL | Request,
  init?: RequestInit,
) => Promise<Response>;

export interface InquiryRequestIdentity {
  inquiryId?: string;
  idempotencyKey?: string;
  operationId?: string;
}

export interface SummaryRequestIdentity {
  idempotencyKey?: string;
  operationId?: string;
}

/** The operations a client sends: each is a kit HTTP route, or a name the host's `send` answers. */
export type KitOperation =
  | 'inquiry'
  | 'summary'
  | 'gate'
  | 'feedback'
  | 'tool-response'
  | 'workflow';

/** A host that answers the kit's operations itself. It gets the operation's
 * name and request body and returns the response the kit's route would. */
export type ClientSend = (
  operation: KitOperation,
  body: Record<string, unknown>,
  signal?: AbortSignal,
) => Promise<Response>;

export interface ClientTransportConfig {
  /** Optional when the host supplies send. */
  baseUrl?: string;
  /** Origin used to resolve a relative base URL. Browser hosts default to
   * `window.location.origin`; non-browser hosts should provide one. */
  origin?: string | (() => string);
  conversationId: string;
  transport?: 'http' | 'sse' | 'websocket' | 'mock';
  /** Host-owned event ingestion is the default; SSE/WebSocket require explicit selection. */
  query?: Record<string, string | number>;
  send?: ClientSend;
  authToken?: string | (() => Promise<string>);
  withCredentials?: boolean;
  /** Read on every stream connection and mutation so controller takeover is
   * reflected without reconstructing the Kit client. */
  requestContext?: () => ClientRequestContext | Promise<ClientRequestContext>;
  /** Mutation authority header names. Paired hosts retain the Pilot defaults;
   * purpose-separated hosts may opt into their own server contract. Stream
   * authority remains in the non-secret SSE query parameters. */
  controllerHeaders?: {
    controllerId: string;
    controllerEpoch: string;
  };
  eventSourceFactory?: ClientEventSourceFactory;
  webSocketFactory?: ClientWebSocketFactory;
  fetch?: ClientFetch;
  mutationIdFactory?: (operation: 'inquiry' | 'summary') => string;
  onStateChange?: (state: CompanionClientState) => void;
  /** Raw tap: every companion_event_v1 envelope, before reduction —
   * hosts fold their own chrome view (transcript, lifecycle, media)
   * from the same stream the kit reduces (G16). */
  onEnvelope?: (event: CompanionEnvelopeV1) => void;
  onHostEvent?: (event: CompanionEnvelopeV1) => void;
  onError?: (error: Error) => void;
}

export type SuggestionFeedbackRating =
  | 'HELPFUL'
  | 'UNHELPFUL'
  | 'CLICKED_AND_COPIED'
  | 'DISMISSED';

export type SuggestionFeedbackReason =
  | 'INCORRECT_POLICY'
  | 'OUTDATED_INFO'
  | 'IRRELEVANT'
  | 'INAPPROPRIATE'
  | 'TOO_SLOW'
  | 'WRONG_SOP_STEP';

export interface SuggestionFeedback {
  suggestionId: string;
  turnIndex?: number;
  sequence?: number;
  rating: SuggestionFeedbackRating;
  reasonCode?: SuggestionFeedbackReason;
  editedText?: string;
}
