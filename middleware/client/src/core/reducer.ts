/** Live compatibility reducer. Canonical events and Replay share one fold. */
import type { CompanionClientState, CompanionEnvelope, CompanionEnvelopeV1, LegacyCompanionEnvelope, ToolExecutionRecord, ToolCallInfoItem, ReactiveMessage } from './types.js';
import { reduceCompanionEvent, reconcileWorkflowState, upsertToolExecution, generateGuidanceContentId } from './canonical-reducer.js';
export { createInitialState, reconcileWorkflowState } from './canonical-reducer.js';


export function normalizeToolExecution(
  info: ToolCallInfoItem | { execution: ToolExecutionRecord } | ToolExecutionRecord,
  timestamp?: string
): ToolExecutionRecord {
  // If already a normalized ToolExecutionRecord
  if ('executionId' in info && 'state' in info && !('toolCall' in info)) {
    return info as ToolExecutionRecord;
  }

  if ('execution' in info) {
    return info.execution;
  }

  const toolCall = (info as ToolCallInfoItem).toolCall;
  const toolCallResult = (info as ToolCallInfoItem).toolCallResult;

  const executionId = toolCall.executionId || toolCall.id || `call_${Date.now()}_${Math.random().toString(36).substring(2, 7)}`;
  const toolName = toolCall.tool || '';
  const actionName = toolCall.action || '';
  const displayName = toolCall.displayName || (toolName && actionName ? `${toolName}:${actionName}` : (toolName || actionName || 'execute'));
  const executedAt = timestamp || new Date().toISOString();
  // D4: carry the wire-provided, already-DLP-safe parameterSummary and
  // static toolDescription through every branch below — dropping them
  // here is exactly the kind of normalization loss D4 measures for.
  const parameterSummary = toolCall.parameterSummary ?? (info as ToolCallInfoItem).parameterSummary;
  const toolDescription = toolCall.toolDescription;
  // Nullable-tolerant: the gateway serialises an absent field as JSON null,
  // which must read the same as it being entirely absent.
  const reviewParameters = toolCall.reviewParameters ?? undefined;
  const resultReceipt = toolCallResult?.resultReceipt != null ? toolCallResult.resultReceipt : (toolCall.resultReceipt ?? undefined);

  // 1. Check tool_call_result.error (typed proto Error)
  if (toolCallResult?.error) {
    const errObj = typeof toolCallResult.error === 'object' ? toolCallResult.error : null;
    const errMsg = errObj ? errObj.message : String(toolCallResult.error);
    const retryable = errObj ? errObj.retryable === true : undefined;

    return {
      executionId,
      displayName,
      tool: toolName,
      action: actionName,
      state: 'FAILED',
      error: errMsg || 'Tool execution error',
      retryable,
      executedAt,
      parameterSummary,
      toolDescription,
      reviewParameters,
      resultReceipt,
    };
  }

  // 2. Parse tool_call_result.content (application JSON payload error envelope)
  if (toolCallResult && (toolCallResult.content !== undefined || toolCallResult.rawContent !== undefined)) {
    let parsed: any = toolCallResult.content;
    if (typeof parsed === 'string') {
      try {
        parsed = JSON.parse(parsed);
      } catch {
        // Plain text content
      }
    }

    if (parsed && typeof parsed === 'object') {
      const isErrorStatus = parsed.status === 'error' || parsed.status === 'ERROR' || parsed.status === 'FAILED';
      const hasErrorMessage = typeof parsed.errorMessage === 'string' && parsed.errorMessage.trim().length > 0;
      const hasErrorField = typeof parsed.error === 'string' && parsed.error.trim().length > 0;

      if (isErrorStatus || hasErrorMessage || hasErrorField) {
        const errorText = parsed.errorMessage || parsed.error || parsed.message || 'Downstream tool execution error';
        return {
          executionId,
          displayName,
          tool: toolName,
          action: actionName,
          state: 'FAILED',
          error: String(errorText),
          retryable: parsed.retryable === true,
          executedAt,
          parameterSummary,
          toolDescription,
          reviewParameters,
          resultReceipt,
        };
      }
    }

    // Clean content -> COMPLETED with bounded resultPreview (DLP pass)
    const contentStr = typeof parsed === 'string' ? parsed : JSON.stringify(parsed);
    const truncated = contentStr.length > 2000;
    const resultPreview = truncated ? contentStr.substring(0, 2000) + '…' : contentStr;

    return {
      executionId,
      displayName,
      tool: toolName,
      action: actionName,
      state: 'COMPLETED',
      resultPreview,
      truncated,
      executedAt,
      parameterSummary,
      toolDescription,
      reviewParameters,
      resultReceipt,
    };
  }

  // 3. Check for Confirmation Gate
  if (toolCall.state === 'NEEDS_CONFIRMATION') {
    return {
      executionId,
      displayName,
      tool: toolName,
      action: actionName,
      state: 'NEEDS_CONFIRMATION',
      confirmationPrompt: toolCall.confirmationPrompt,
      executedAt,
      parameterSummary,
      toolDescription,
      reviewParameters,
      resultReceipt,
    };
  }

  // 4. In-flight TRIGGERED / RUNNING state
  if (toolCall.state === 'TRIGGERED' || toolCall.state === 'RUNNING') {
    return {
      executionId,
      displayName,
      tool: toolName,
      action: actionName,
      state: 'TRIGGERED',
      executedAt,
      parameterSummary,
      toolDescription,
      reviewParameters,
      resultReceipt,
    };
  }

  if (toolCall.state === 'CANCELLED') {
    return {
      executionId,
      displayName,
      tool: toolName,
      action: actionName,
      state: 'CANCELLED',
      executedAt,
      parameterSummary,
      toolDescription,
      reviewParameters,
      resultReceipt,
    };
  }

  return {
    executionId,
    displayName,
    tool: toolName,
    action: actionName,
    state: toolCall.state || 'COMPLETED',
    executedAt,
    parameterSummary,
    toolDescription,
    reviewParameters,
    resultReceipt,
  };
}

export function companionStateReducer(
  prevState: CompanionClientState, incoming: CompanionEnvelope,
): CompanionClientState {
  if ('schemaVersion' in incoming && incoming.schemaVersion === 'companion_event_v1') {
    return reduceCompanionEvent(prevState, incoming as CompanionEnvelopeV1);
  }
  // 2. Legacy / Dialogflow Field 10 Envelope Handling
  const legacy = incoming as LegacyCompanionEnvelope;
  if (typeof legacy.turnIndex === 'number' && legacy.turnIndex < prevState.lastCommittedTurnIndex) {
    return prevState;
  }

  const nextState: CompanionClientState = {
    ...prevState,
    lastCommittedTurnIndex: typeof legacy.turnIndex === 'number' ? legacy.turnIndex : prevState.lastCommittedTurnIndex,
    lastSequence: Math.max(prevState.lastSequence, legacy.sequence || (legacy.turnIndex ?? 0)),
    pendingGates: { ...prevState.pendingGates },
    executedTools: [...prevState.executedTools],
    toolExecutions: [...prevState.toolExecutions],
    reactiveThread: [...prevState.reactiveThread],
    blackboard: { ...prevState.blackboard },
    guidances: [...prevState.guidances],
    statuses: [...(prevState.statuses || [])],
  };

  const payload = legacy.generateCompanionSuggestionsResponse;
  if (!payload) return nextState;

  // Proactive Guidance Updates
  //
  // B6: an empty `guidances` list is a no-op, not a clear. REQ-B5 makes
  // empty turns routine (most turns past six return nothing from the
  // provider), so a literal `[] ` here just means "no new guidance this
  // turn" — it must never erase what accumulated earlier. The only things
  // that remove a card are the agent dismissing it, the call ending, or a
  // later payload replacing it by the same `contentId` (handled below).
  if (payload.guidances !== undefined && payload.guidances.length > 0) {
    for (const item of payload.guidances) {
      const contentId = generateGuidanceContentId(item);
      const itemWithId = { ...item, contentId };
      const gIdx = nextState.guidances.findIndex((g) => (g.contentId || g.id) === contentId);
      if (gIdx >= 0) {
        nextState.guidances[gIdx] = itemWithId;
      } else {
        nextState.guidances.push(itemWithId);
      }

      if (item.workflowState) {
        nextState.workflow = reconcileWorkflowState(prevState.workflow, item.workflowState);
        for (const step of item.workflowState.steps) {
          if (step.collectedVariables) {
            nextState.blackboard = {
              ...nextState.blackboard,
              ...step.collectedVariables,
            };
          }
        }
      }
    }
  }

  // Reactive Response Updates
  if (payload.reactiveResponse && payload.reactiveResponse.response) {
    const reactive = payload.reactiveResponse;
    const assistantMsg: ReactiveMessage = {
      id: reactive.inquiryId || `resp_${Date.now()}`,
      role: 'assistant',
      content: reactive.response,
      timestamp: legacy.timestamp || new Date().toISOString(),
      grounding: reactive.groundingSources,
      toolExecutions: reactive.toolExecutions,
    };

    const existingIndex = nextState.reactiveThread.findIndex(
      (m) => m.id === assistantMsg.id && m.role === 'assistant'
    );

    if (existingIndex >= 0) {
      nextState.reactiveThread[existingIndex] = assistantMsg;
    } else {
      nextState.reactiveThread.push(assistantMsg);
    }
    nextState.isGenerating = false;
  }

  // Server-side Tool Telemetry & Confirmation Gates per COMMUNICATION.md A1
  if (payload.toolCallInfo && payload.toolCallInfo.length > 0) {
    for (const info of payload.toolCallInfo) {
      const normalized = normalizeToolExecution(info, legacy.timestamp);
      nextState.toolExecutions = upsertToolExecution(nextState.toolExecutions, normalized);
      nextState.executedTools = nextState.toolExecutions;

      const gateId = normalized.executionId;
      if (normalized.state === 'NEEDS_CONFIRMATION') {
        const paramSummary = (info as any).parameterSummary || (info.toolCall as any).parameterSummary;
        nextState.pendingGates[gateId] = {
          id: gateId,
          gateId,
          executionId: gateId,
          actionDescription: info.toolCall?.confirmationPrompt || `Execute ${normalized.displayName}`,
          parameterSummary: paramSummary && typeof paramSummary === 'object' ? paramSummary : undefined,
          timestamp: legacy.timestamp || new Date().toISOString(),
          status: 'PENDING',
        };
      } else if (normalized.state === 'COMPLETED' || normalized.state === 'FAILED' || normalized.state === 'CANCELLED') {
        delete nextState.pendingGates[gateId];
      }
    }
  }

  // Additional Surfaces
  if (payload.sentiment) {
    nextState.sentiment = payload.sentiment;
  }
  if (payload.smartReplies) {
    nextState.smartReplies = payload.smartReplies.replies;
  }
  if (payload.summary) {
    nextState.summary = payload.summary.sections;
  }
  if (payload.translation) {
    const msgId = payload.translation.messageId || `turn_${legacy.turnIndex}`;
    nextState.translations = {
      ...(nextState.translations || {}),
      [msgId]: payload.translation,
    };
  }
  if (payload.workflowState) {
    nextState.workflow = reconcileWorkflowState(prevState.workflow, payload.workflowState);
  }

  return nextState;
}
