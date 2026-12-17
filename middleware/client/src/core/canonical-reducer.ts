/** Canonical event reduction shared by live clients and Companion Replay.
 * No transports, legacy adaptation, clock, or random identity generation. */
import type {
  CompanionClientState,
  CompanionEnvelopeV1,
  WorkflowState,
  ToolExecutionRecord,
  GuidanceItem,
  ReactiveMessage,
  CitationSourceKind,
  WireCitationSourceKind,
} from './types.js';

/** One grounding vocabulary reaches state. A non-console Companion backend
 * labels a retrieved document with the provider's own grounding-chunk field
 * name (`retrieved_context`); the console gateway labels the same thing
 * `document` (`provider_events/normalizer.py` `_citations`). Normalizing the
 * alias here — at the envelope boundary — keeps state, recordings and the UIM
 * adapter on the canonical pair instead of silently degrading an unrecognized
 * label to a web chip. */
export function normalizeSourceKind(
  kind: WireCitationSourceKind | null | undefined,
): CitationSourceKind | undefined {
  if (kind == null) return undefined;
  return kind === 'retrieved_context' ? 'document' : kind;
}

export function createInitialState(conversationId: string): CompanionClientState {
  return {
    conversationId,
    lastSequence: 0,
    lastCommittedTurnIndex: -1,
    seenEventIds: {},
    isStreaming: false,
    isGenerating: false,
    guidances: [],
    workflow: null,
    reactiveThread: [],
    operations: {},
    pendingGates: {},
    executedTools: [],
    toolExecutions: [],
    blackboard: {},
    smartReplies: [],
    summary: null,
    translations: {},
    statuses: [],
    callSession: null,
  };
}

export function reconcileWorkflowState(
  prev: WorkflowState | null,
  incoming: WorkflowState
): WorkflowState {
  if (!prev) return incoming;
  const sameWorkflow = prev.workflowId === incoming.workflowId;
  const sameExecution = (prev.executionId ?? 1) === (incoming.executionId ?? 1);
  if (!sameWorkflow || !sameExecution) {
    return incoming;
  }

  // Additive parameter merge across steps within the same workflow execution
  const mergedSteps = incoming.steps.map((incomingStep) => {
    const prevStep = prev.steps.find((s) => s.stepId === incomingStep.stepId);
    if (!prevStep) return incomingStep;

    return {
      ...incomingStep,
      collectedVariables: {
        ...(prevStep.collectedVariables || {}),
        ...(incomingStep.collectedVariables || {}),
      },
    };
  });

  return {
    ...incoming,
    steps: mergedSteps,
  };
}

/**
 * Upserts a tool execution record with latest-state-wins semantics
 */
export function upsertToolExecution(
  list: ToolExecutionRecord[],
  record: ToolExecutionRecord
): ToolExecutionRecord[] {
  const index = list.findIndex((item) => item.executionId === record.executionId);
  if (index >= 0) {
    const existing = list[index];
    if (!existing) return [...list, record];
    const isTerminal =
      existing.state === 'COMPLETED' ||
      existing.state === 'FAILED' ||
      existing.state === 'CANCELLED';
    const isIncomingTerminal =
      record.state === 'COMPLETED' ||
      record.state === 'FAILED' ||
      record.state === 'CANCELLED';
    if (isTerminal && !isIncomingTerminal) {
      return list;
    }
    const updated = [...list];
    updated[index] = { ...updated[index], ...record };
    return updated;
  }
  return [...list, record];
}

/**
 * Generates a stable contentId hash for guidance deduplication
 */
export function generateGuidanceContentId(item: GuidanceItem): string {
  if (item.contentId) return item.contentId;
  const parts = [
    item.title || '',
    item.suggestedReply?.text || '',
    item.suggestedAction?.guideline || '',
    item.suggestedAction?.state || '',
  ];
  return parts.join('|');
}

/** Upsert one operation record: first arrival's startedAt sticks; a
 * question or error seen once survives later state-only updates. */
function upsertOperation(
  operations: CompanionClientState['operations'],
  operationId: string,
  state: 'submitted' | 'waiting' | 'completed' | 'failed',
  occurredAt: string,
  question?: string,
  errorMessage?: string
): CompanionClientState['operations'] {
  const existing = Object.hasOwn(operations, operationId) ? operations[operationId] : undefined;
  const terminal = existing?.state === 'completed' || existing?.state === 'failed';
  const nextState = terminal && (state === 'submitted' || state === 'waiting') ? existing.state : state;
  return {
    ...operations,
    [operationId]: {
      operationId,
      state: nextState,
      question: question ?? existing?.question,
      errorMessage: errorMessage ?? existing?.errorMessage,
      startedAt: existing?.startedAt ?? occurredAt,
      updatedAt: occurredAt,
    },
  };
}

/** isGenerating derives from the operations map whenever any operation
 * has been seen (G15-R1: a single toggled boolean breaks under
 * overlapping operations); flows that never emit operation events keep
 * the legacy toggle behavior. */
function deriveIsGenerating(nextState: CompanionClientState, legacy: boolean): boolean {
  const operations = Object.values(nextState.operations);
  if (operations.length === 0) return legacy;
  return operations.some((op) => op.state === 'submitted' || op.state === 'waiting');
}

export function reduceCompanionEvent(
  prevState: CompanionClientState,
  v1: CompanionEnvelopeV1,
): CompanionClientState {
  // Dedupe on eventId
  if (v1.eventId && Object.hasOwn(prevState.seenEventIds, v1.eventId)) {
    return prevState;
  }

  // Sequence check (reject out-of-order stale packets)
  if (typeof v1.sequence === 'number' && v1.sequence < prevState.lastSequence) {
    return prevState;
  }

  const nextState: CompanionClientState = {
    ...prevState,
    lastSequence: Math.max(prevState.lastSequence, v1.sequence || 0),
    seenEventIds: {
      ...prevState.seenEventIds,
      ...(v1.eventId ? { [v1.eventId]: true } : {}),
    },
    pendingGates: { ...prevState.pendingGates },
    operations: { ...prevState.operations },
    executedTools: [...prevState.executedTools],
    toolExecutions: [...prevState.toolExecutions],
    reactiveThread: [...prevState.reactiveThread],
    guidances: [...prevState.guidances],
    blackboard: { ...prevState.blackboard },
    statuses: [...(prevState.statuses || [])],
  };

  const payload = v1.payload;
  if (!payload) return nextState;

  switch (payload.type) {
    case 'conversation_state':
      // Update callSession status if active
      if (nextState.callSession) {
        nextState.callSession = {
          ...nextState.callSession,
          status: payload.stage === 'active_voice' ? 'IN_CALL' : (payload.stage === 'ended' ? 'DISCONNECTED' : nextState.callSession.status),
        };
      }
      break;

    case 'participant_media':
      if (nextState.callSession) {
        nextState.callSession = {
          ...nextState.callSession,
          isMuted: payload.muted,
        };
      }
      break;

    case 'human_message':
      // Transcript turn from end_user or human_agent
      break;

    case 'companion_message': {
      const textParts = payload.parts
        .filter((p) => p.type === 'text')
        .map((p) => (p as { text: string }).text)
        .join('\n\n');

      const citations = payload.parts
        .filter((p) => p.type === 'citation')
        .map((p) => {
          const c = p as { title: string; uri?: string | null; snippet?: string | null; sourceKind?: WireCitationSourceKind | null };
          return { title: c.title, uri: c.uri || '', snippet: c.snippet ?? undefined, sourceKind: normalizeSourceKind(c.sourceKind) };
        });

      const assistantMsg: ReactiveMessage = {
        id: payload.messageId,
        role: 'assistant',
        content: textParts,
        timestamp: v1.occurredAt,
        operationId: payload.operationId ?? undefined,
        grounding: citations.length > 0 ? citations : undefined,
        toolExecutions: payload.toolExecutions,
      };

      const existingIdx = nextState.reactiveThread.findIndex(
        (m) => m.id === assistantMsg.id && m.role === 'assistant'
      );

      if (existingIdx >= 0) {
        nextState.reactiveThread[existingIdx] = assistantMsg;
      } else {
        nextState.reactiveThread.push(assistantMsg);
      }
      // The answer implicitly completes its operation (covers BFFs
      // that never emit an explicit completed update).
      if (payload.operationId) {
        nextState.operations = upsertOperation(
          nextState.operations,
          payload.operationId,
          'completed',
          v1.occurredAt
        );
      }
      nextState.isGenerating = deriveIsGenerating(nextState, false);
      break;
    }

    case 'operator_inquiry': {
      const userMsg: ReactiveMessage = {
        id: payload.inquiryId || `inq_${v1.sequence}`,
        role: 'user',
        content: payload.question,
        timestamp: payload.occurredAt || v1.occurredAt,
        operationId: payload.operationId ?? undefined,
      };

      // Dedup is by id ONLY (G15-R1a): `ask()` generates the
      // inquiryId and the BFF echoes it, so the optimistic message
      // and the stream echo share an id. Content/time heuristics
      // duplicated under clock skew and churned message identity.
      const existingIdx = nextState.reactiveThread.findIndex((m) => m.id === userMsg.id);
      if (existingIdx >= 0) {
        nextState.reactiveThread[existingIdx] = userMsg;
      } else {
        nextState.reactiveThread.push(userMsg);
      }

      if (payload.operationId) {
        nextState.operations = upsertOperation(
          nextState.operations,
          payload.operationId,
          nextState.operations[payload.operationId]?.state ?? 'submitted',
          payload.occurredAt || v1.occurredAt,
          payload.question
        );
      }
      nextState.isGenerating = deriveIsGenerating(nextState, true);
      break;
    }

    case 'operation_update': {
      const occurredAt = v1.occurredAt;
      nextState.operations = upsertOperation(
        nextState.operations,
        payload.operationId,
        payload.state,
        occurredAt,
        payload.question ?? undefined,
        payload.errorMessage ?? undefined
      );

      // Project the question only if no message carries this
      // operation yet (G15-R1d: never replace an inquiry message —
      // that churned its id and timestamp). Emitters should put the
      // question on operator_inquiry; this is the fallback.
      if (payload.question) {
        const alreadyCarried = nextState.reactiveThread.some(
          (m) =>
            m.role === 'user' &&
            (m.operationId === payload.operationId || m.id === `q_${payload.operationId}`)
        );
        if (!alreadyCarried) {
          nextState.reactiveThread.push({
            id: `q_${payload.operationId}`,
            role: 'user',
            content: payload.question,
            timestamp: occurredAt,
            operationId: payload.operationId,
          });
        }
      }
      nextState.isGenerating = deriveIsGenerating(nextState, nextState.isGenerating);
      break;
    }

    case 'proactive_guidance': {
      const contentId = payload.contentId || generateGuidanceContentId(payload as unknown as GuidanceItem);
      const guidanceItem: GuidanceItem = {
        id: payload.guidanceId,
        contentId,
        title: payload.title,
        suggestedReply: payload.suggestedReply,
        suggestedAction: payload.suggestedAction,
        instructionSource: payload.instructionSource,
        knowledgeSources: payload.knowledgeSources,
        suggestedQuestions: payload.suggestedQuestions,
        workflowState: payload.workflowState,
        suggestedWorkflows: payload.suggestedWorkflows,
        toolExecutions: payload.toolExecutions,
      };

      const gIdx = nextState.guidances.findIndex(
        (g) => (g.contentId || g.id) === contentId
      );
      if (gIdx >= 0) {
        nextState.guidances[gIdx] = guidanceItem;
      } else {
        nextState.guidances = [guidanceItem, ...nextState.guidances];
      }

      if (payload.workflowState) {
        const matchedSugg = payload.suggestedWorkflows?.find(
          (sw) => sw.workflowId === payload.workflowState?.workflowId
        );
        const enrichedWf: WorkflowState = {
          ...payload.workflowState,
          workflowDisplayName:
            payload.workflowState.workflowDisplayName ||
            matchedSugg?.displayName ||
            matchedSugg?.workflowTitle ||
            payload.workflowState.workflowId,
          workflowTitle:
            payload.workflowState.workflowTitle ||
            matchedSugg?.workflowTitle ||
            matchedSugg?.displayName,
          workflowDescription:
            payload.workflowState.workflowDescription ||
            matchedSugg?.workflowDescription ||
            (matchedSugg?.description ?? undefined),
          suggestedWorkflows:
            payload.workflowState.suggestedWorkflows ?? payload.suggestedWorkflows,
        };
        nextState.workflow = reconcileWorkflowState(prevState.workflow, enrichedWf);
        for (const step of payload.workflowState.steps) {
          if (step.collectedVariables) {
            nextState.blackboard = {
              ...nextState.blackboard,
              ...step.collectedVariables,
            };
          }
        }
      }
      break;
    }

    case 'gate_pending': {
      const gate = payload.gate;
      const targetExecutionId = gate.executionId || gate.gateId || gate.id;
      const existingExecution = nextState.toolExecutions.find(
        (t) => t.executionId === targetExecutionId
      );
      if (
        existingExecution &&
        (existingExecution.state === 'COMPLETED' ||
          existingExecution.state === 'FAILED' ||
          existingExecution.state === 'CANCELLED')
      ) {
        break;
      }
      nextState.pendingGates = { ...nextState.pendingGates, [gate.gateId || gate.id]: gate };
      break;
    }

    case 'tool_execution': {
      const execution = payload.execution;
      nextState.toolExecutions = upsertToolExecution(nextState.toolExecutions, execution);
      nextState.executedTools = nextState.toolExecutions;

      // If completed or cancelled, remove any corresponding pending gate
      if (execution.state === 'COMPLETED' || execution.state === 'FAILED' || execution.state === 'CANCELLED') {
        for (const [gateId, gate] of Object.entries(nextState.pendingGates)) {
          if (gate.executionId === execution.executionId) delete nextState.pendingGates[gateId];
        }
      }
      break;
    }

    case 'smart_reply':
      nextState.smartReplies = payload.replies;
      break;

    case 'sentiment':
      nextState.sentiment = payload;
      break;

    case 'summary':
      nextState.summary = payload.sections;
      break;

    case 'translation': {
      const msgId = payload.messageId || `trans_${v1.sequence}`;
      nextState.translations = {
        ...(nextState.translations || {}),
        [msgId]: payload,
      };
      break;
    }

    case 'companion_status':
      nextState.statuses = nextState.statuses || [];
      nextState.statuses.push(payload);
      break;

    case 'workflow_state':
      nextState.workflow = reconcileWorkflowState(prevState.workflow, payload.workflow);
      break;

    case 'blackboard_update':
      nextState.blackboard = {
        ...nextState.blackboard,
        ...payload.variables,
      };
      break;
  }

  return nextState;
}

export interface FoldedGuidance {
  guidance: GuidanceItem;
  updateCount: number;
}

function guidanceGroupKey(item: GuidanceItem): string {
  return item.title || item.instructionSource?.playbookName || item.id;
}

function resolveLatestExecutions(
  executions: ToolExecutionRecord[] | undefined,
  latestById: Map<string, ToolExecutionRecord>,
): ToolExecutionRecord[] {
  if (!executions || executions.length === 0) return [];
  return executions.map((execution) => latestById.get(execution.executionId) ?? execution);
}

function unionExecutions(
  base: ToolExecutionRecord[],
  incoming: ToolExecutionRecord[],
): ToolExecutionRecord[] {
  if (incoming.length === 0) return base;
  const seen = new Set(base.map((execution) => execution.executionId));
  const merged = [...base];
  for (const execution of incoming) {
    if (seen.has(execution.executionId)) continue;
    seen.add(execution.executionId);
    merged.push(execution);
  }
  return merged;
}

export function foldGuidanceFeed(
  guidances: GuidanceItem[],
  toolExecutions: ToolExecutionRecord[],
): FoldedGuidance[] {
  const latestById = new Map(toolExecutions.map((execution) => [execution.executionId, execution]));
  const order: string[] = [];
  const folded = new Map<string, FoldedGuidance>();

  for (const item of guidances) {
    const key = guidanceGroupKey(item);
    const resolvedExecutions = resolveLatestExecutions(item.toolExecutions, latestById);
    const existing = folded.get(key);

    if (!existing) {
      order.push(key);
      folded.set(key, {
        guidance: { ...item, toolExecutions: resolvedExecutions },
        updateCount: 1,
      });
      continue;
    }

    const hasReply = Boolean(existing.guidance.suggestedReply?.text);
    const backfillReply = !hasReply && item.suggestedReply?.text ? item.suggestedReply : undefined;

    folded.set(key, {
      guidance: {
        ...existing.guidance,
        suggestedReply: backfillReply ?? existing.guidance.suggestedReply,
        toolExecutions: unionExecutions(existing.guidance.toolExecutions ?? [], resolvedExecutions),
      },
      updateCount: existing.updateCount + 1,
    });
  }

  return order.map((key) => folded.get(key)!);
}
